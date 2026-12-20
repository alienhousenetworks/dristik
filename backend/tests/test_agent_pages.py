"""AXP Agent Pages: compiler, bot verification, approval, edge delivery, parity, freshness, auto-update. No network."""
from __future__ import annotations

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient

from app.agent_pages import bots, compiler, edge, service

PAGE = """<!DOCTYPE html><html lang="en"><head><title>Acme CRM Pricing</title>
<link rel="canonical" href="https://acmecrm.in/pricing"><style>.x{color:red}</style>
<script src="https://www.googletagmanager.com/gtag/js?id=G-1"></script>
<meta name="author" content="Priya Shah"><meta property="article:published_time" content="2026-03-01">
<script type="application/ld+json">{"@context":"https://schema.org","@type":"Organization","name":"Acme CRM"}</script>
</head><body><header><nav><a href="/">Home</a><a href="/blog">Blog</a></nav></header>
<div class="cookie-consent">We use cookies.</div>
<main><h1>Acme CRM pricing</h1><p class="lead">Acme CRM costs ₹999 per user per month on Starter and ₹2,499 on Growth.</p>
<h3>What is included?</h3><p>Starter includes 1,000 contacts, email sync and WhatsApp integration for small sales teams.</p>
<table><tr><th>Plan</th><th>Price</th></tr><tr><td>Starter</td><td>₹999</td></tr><tr><td>Growth</td><td>₹2,499</td></tr></table>
<h2>Is there a free trial?</h2><p>Yes, a 14-day free trial with no card. See <a href="https://www.g2.com/p/acme">G2 reviews</a>.</p>
<div class="share-buttons">Share on X</div><img src="https://px.example.com/pixel.gif" width="1" height="1"></main>
<footer><p>© 2026 Acme CRM.</p></footer></body></html>"""
GPT_UA = "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.2; +https://openai.com/gptbot"
RANGES = {"prefixes": [{"ipv4Prefix": "20.171.206.0/24"}]}


def test_compiler_outputs_report_and_tokens():
    a = compiler.compile_page(PAGE, "https://acmecrm.in/pricing", project={"primary_domain": "acmecrm.in"},
                              options={"fix_heading_hierarchy", "add_faq_schema"})
    md = a["markdown"]
    assert md.startswith("# Acme CRM pricing") and "| Starter | ₹999 |" in md and "## What is included?" in md
    assert "cookies" not in md and "Home" not in md and "Share on X" not in md and "gtag" not in a["clean_html"]
    cats = {r["category"] for r in a["report"]["removed"]}
    assert {"navigation", "widgets", "tracking_scripts", "tracking_pixels", "styling"} <= cats
    pres = a["report"]["preserved"]
    assert pres["prices"] == ["₹2,499", "₹999"] and not pres["prices_missing"] and pres["author"] == "Priya Shah"
    assert a["tokens"]["content_preservation_pct"] == 100.0 and a["added_words"] == 0
    assert a["tokens"]["markdown"] < a["tokens"]["original_html"] and a["tokens"]["token_reduction_pct"] > 0
    assert [g["@type"] for g in a["jsonld"]["generated"]] == ["WebPage", "FAQPage"]
    assert a["jsonld"]["source"][0]["name"] == "Acme CRM"  # the page's own structured data is kept as-is
    assert a["extraction"]["external_references"][0]["url"] == "https://www.g2.com/p/acme"
    assert len(a["content_hash"]) == 64 and a["report"]["hashes"]["source_html"] == a["source_html_sha256"]
    # Compiling twice gives the same artifact.
    assert compiler.compile_page(PAGE, "https://acmecrm.in/pricing", options={"fix_heading_hierarchy", "add_faq_schema"},
                                 project={"primary_domain": "acmecrm.in"})["artifact_hash"] == a["artifact_hash"]


def test_bot_identification_and_verification(monkeypatch):
    assert bots.identify(GPT_UA)["token"] == "GPTBot"
    assert bots.identify("Mozilla/5.0 (compatible; Applebot-Extended/0.1)")["token"] == "Applebot-Extended"
    assert bots.identify("Mozilla/5.0 Chrome/126") is None

    async def fetch(url):
        return RANGES

    gpt = bots.identify(GPT_UA)
    assert asyncio.run(bots.verify(gpt, "20.171.206.7", fetch=fetch))["status"] == "verified"
    assert asyncio.run(bots.verify(gpt, "1.2.3.4", fetch=fetch))["status"] == "failed"
    assert asyncio.run(bots.verify(bots.identify("ClaudeBot/1.0"), "1.2.3.4"))["status"] == "unverifiable"
    assert asyncio.run(bots.verify(bots.identify("ClaudeBot/1.0"), "1.2.3.4", ["1.2.3.0/24"]))["status"] == "verified"
    monkeypatch.setattr(bots, "resolver", lambda ip: ("crawl-66-249-66-1.googlebot.com", [ip]))
    monkeypatch.setattr(bots, "_dns", {})
    g = dict(bots.identify("Googlebot/2.1"), ranges=[])
    assert asyncio.run(bots.verify(g, "66.249.66.1"))["status"] == "verified"
    monkeypatch.setattr(bots, "resolver", lambda ip: ("crawl.googlebot.com.evil.net", [ip]))
    monkeypatch.setattr(bots, "_dns", {})
    assert asyncio.run(bots.verify(g, "66.249.66.2"))["status"] == "failed"


def test_edge_scripts_never_embed_the_key():
    for p in edge.PLATFORMS:
        s = edge.script(p, "https://api.dristik.test", {"edge_timeout_ms": 1500})
        assert "GPTBot" in s["code"] and "axp_" not in s["code"].replace("axp_key", "").replace("axp_config", "")
        assert s["setup"] and s["notes"]
    with pytest.raises(ValueError):
        edge.script("not-a-platform", "https://x", {})


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    site = {"html": PAGE, "status": 200}

    async def fake_fetch(url, ua=service.HUMAN_UA, extra_headers=None):
        return site["status"], url, site["html"], {}

    async def ranges(url):
        return RANGES

    monkeypatch.setattr(service, "fetch", fake_fetch)
    monkeypatch.setattr(bots, "_http_json", ranges)
    monkeypatch.setattr(bots, "_ranges", {})
    return site


def _signup(c: TestClient) -> None:
    assert c.post("/api/v1/auth/signup", json={"full_name": "Page Owner", "email": f"ap_{uuid.uuid4().hex[:8]}@example.com",
                                               "password": "OwnerPass1", "organization_name": f"AP {uuid.uuid4().hex[:6]}"}).status_code == 200


def test_lifecycle_delivery_parity_and_rollback(env):
    from app.main import app

    c = TestClient(app)
    _signup(c)
    pid = c.post("/api/v1/projects", json={"primary_domain": "acmecrm.in"}).json()["project_id"]
    b = f"/api/v1/projects/{pid}/agent-pages"
    res = c.post(b + "/pages", json={"urls": ["https://acmecrm.in/pricing", "https://evil.example/x", "acmecrm.in/pricing/"]}).json()
    assert len(res["added"]) == 1 and [s["reason"] for s in res["skipped"]][0].startswith("evil.example")
    page_id = res["added"][0]["page_id"]

    v1 = c.post(b + f"/pages/{page_id}/compile", json={"options": ["add_faq_schema"]}).json()
    assert v1["status"] == "pending_review" and v1["validation"]["status"] == "passed", v1["validation"]
    assert c.post(b + f"/versions/{v1['version_id']}/publish").status_code == 409  # not approved yet
    assert c.post(b + f"/versions/{v1['version_id']}/approve", json={}).json()["status"] == "approved"
    dep = c.post(b + f"/versions/{v1['version_id']}/publish").json()
    assert dep["action"] == "publish"

    # Delivery stays off until an edge key exists and the customer turns it on.
    assert c.put(b + "/settings", json={"enabled": True}).status_code == 409
    key = c.post(b + "/edge/keys").json()["key"]
    assert c.put(b + "/settings", json={"enabled": True}).json()["enabled"] is True

    e = "/api/v1/axp/edge"
    H = {"x-axp-key": key}
    url = "https://www.acmecrm.in/pricing?utm_source=x"
    assert c.post(e + "/resolve", json={"url": url, "ua": GPT_UA, "ip": "20.171.206.9"}).status_code == 401
    served = c.post(e + "/resolve", headers=H, json={"url": url, "ua": GPT_UA, "ip": "20.171.206.9"}).json()
    assert served["decision"] == "serve" and served["version_id"] == v1["version_id"] and served["format"] == "html"
    md = c.post(e + "/resolve", headers=H, json={"url": url, "ua": GPT_UA, "ip": "20.171.206.9", "accept": "text/markdown"}).json()
    assert md["format"] == "markdown"
    spoof = c.post(e + "/resolve", headers=H, json={"url": url, "ua": GPT_UA, "ip": "8.8.8.8"}).json()
    assert spoof == {"decision": "origin", "reason": "verification_failed"}
    assert c.post(e + "/resolve", headers=H, json={"url": url, "ua": "Mozilla/5.0 Chrome", "ip": "8.8.8.8"}).json()["reason"] == "not_an_ai_crawler"
    assert c.post(e + "/resolve", headers=H, json={"url": url, "ua": "ClaudeBot/1.0", "ip": "8.8.8.8"}).json()["reason"] == "unverifiable"
    assert c.post(e + "/resolve", headers=H, json={"url": "https://acmecrm.in/other", "ua": GPT_UA, "ip": "20.171.206.9"}).json()["reason"] == "no_agent_page"
    body = c.get(e + f"/page/{v1['version_id']}", headers=H)
    assert body.status_code == 200 and "immutable" in body.headers["cache-control"] and "₹2,499" in body.text
    sv = c.get(e + "/serve", headers={**H, "x-axp-original-url": url, "user-agent": GPT_UA, "x-axp-client-ip": "20.171.206.9"})
    assert sv.status_code == 200 and sv.headers["x-agent-page"] == v1["version_id"] and "private" in sv.headers["cache-control"]
    fb = c.get(e + "/serve", headers={**H, "x-axp-original-url": url, "user-agent": GPT_UA, "x-axp-client-ip": "8.8.8.8"})
    assert fb.status_code == 204
    sim = c.post(b + "/simulate", json={"url": url, "user_agent": GPT_UA, "ip": "1.1.1.1"}).json()
    assert sim["decision"] == "origin" and sim["reason"] == "verification_failed" and sim["reason_text"]

    # The site changes: the published version no longer matches what people see → not served; a new version waits.
    env["html"] = PAGE.replace("₹2,499", "₹2,999")
    chk = c.post(b + f"/pages/{page_id}/check").json()
    assert chk["result"] == "recompiled_pending_review"
    assert c.post(e + "/resolve", headers=H, json={"url": url, "ua": GPT_UA, "ip": "20.171.206.9"}).json()["reason"] == "parity_drift"
    v2 = c.get(b + f"/versions/{chk['version_id']}").json()
    assert v2["version_no"] == 2 and "options" in (v2["proposal"] or {})
    d = c.get(b + f"/versions/{v1['version_id']}/diff/{v2['version_id']}").json()
    assert "₹2,999" in d["diff"] and d["lines_added"] >= 1
    c.post(b + f"/versions/{v2['version_id']}/approve", json={})
    c.post(b + f"/versions/{v2['version_id']}/publish")
    assert c.post(e + "/resolve", headers=H, json={"url": url, "ua": GPT_UA, "ip": "20.171.206.9"}).json()["version_id"] == v2["version_id"]

    # Rolling back to v1 is recorded, but v1 is not served because it no longer matches the live page.
    rb = c.post(b + f"/pages/{page_id}/rollback", json={"version_id": v1["version_id"]}).json()
    assert rb["action"] == "rollback" and rb["detail"]["warning"]
    assert c.post(e + "/resolve", headers=H, json={"url": url, "ua": GPT_UA, "ip": "20.171.206.9"}).json()["reason"] == "parity_drift"
    c.post(b + f"/pages/{page_id}/rollback", json={"version_id": v2["version_id"]})
    assert c.post(b + f"/pages/{page_id}/withdraw", json={"note": "test"}).json()["action"] == "withdraw"
    assert c.post(e + "/resolve", headers=H, json={"url": url, "ua": GPT_UA, "ip": "20.171.206.9"}).json()["reason"] == "not_published"
    assert c.get(e + f"/page/{v1['version_id']}", headers=H).status_code == 200  # immutable bodies stay addressable…
    # …but only the resolve answer decides what is served, and it is never cached.

    page = c.get(b + f"/pages/{page_id}").json()
    assert [v["status"] for v in page["versions"]] == ["withdrawn", "rolled_back"]
    assert {x["action"] for x in page["deployments"]} == {"publish", "rollback", "withdraw"}
    assert {"compiled", "source_changed", "held_for_review", "published", "rolled_back", "withdrawn"} <= {x["kind"] for x in page["events"]}
    deliv = c.get(b + "/delivery").json()
    assert sum(r["served"] for r in deliv["by_day"]) >= 4 and deliv["by_verification"].get("failed", 0) >= 2
    tok = c.get(b + "/tokens").json()
    assert tok["pages"][0]["token_reduction_pct"] > 0 and tok["method"].startswith("estimated")
    ov = c.get(b + "/overview").json()
    assert ov["pages"] == 1 and ov["requests_30d"]["served"] >= 4
    for p in edge.PLATFORMS:
        assert c.get(b + "/edge/script", params={"platform": p}).json()["code"]
    ch = c.get(b + "/cache-health").json()["pages"][0]
    assert ch["state"] == "not_published" and ch["requests_7d"]["served"] >= 4
    ba = c.get(b + "/bot-access").json()
    pol = {x["token"]: x["policy"] for x in ba["bots"]}
    assert pol["GPTBot"] == "eligible" and pol["ClaudeBot"] == "unverifiable" and pol["Bytespider"] == "operator_not_allowed"
    assert next(x for x in ba["bots"] if x["token"] == "GPTBot")["requests_30d"]["served"] >= 4
    assert c.delete(b + f"/pages/{page_id}").status_code == 200

    other = TestClient(app)
    _signup(other)
    assert other.get(b + "/pages").status_code == 404
    assert other.get(b + f"/versions/{v1['version_id']}").status_code == 404


def test_probe_rules_auto_publish_and_safety(env):
    from app.main import app

    c = TestClient(app)
    _signup(c)
    pid = c.post("/api/v1/projects", json={"primary_domain": "acmecrm.in"}).json()["project_id"]
    b = f"/api/v1/projects/{pid}/agent-pages"
    page_id = c.post(b + "/pages", json={"urls": ["https://acmecrm.in/pricing"]}).json()["added"][0]["page_id"]
    v1 = c.post(b + f"/pages/{page_id}/compile", json={}).json()
    c.put(b + "/settings", json={"require_separate_approver": True})
    assert c.post(b + f"/versions/{v1['version_id']}/approve", json={}).status_code == 403
    c.put(b + "/settings", json={"require_separate_approver": False, "auto_publish": True})
    c.post(b + f"/versions/{v1['version_id']}/approve", json={})
    c.post(b + f"/versions/{v1['version_id']}/publish")
    org = c.get(b + f"/versions/{v1['version_id']}").json()["org_id"]

    # Delivery is off, but a signed probe (used by Verify deployment) still gets the page; a forged one does not.
    good = asyncio.run(service.decide(org, pid, "https://acmecrm.in/pricing", "curl", "1.1.1.1", probe=service.probe_token(org, pid), log=False))
    assert good["decision"] == "serve" and good["verification"] == "probe"
    bad = asyncio.run(service.decide(org, pid, "https://acmecrm.in/pricing", GPT_UA, "1.1.1.1", probe="Zm9vLmJhcg==", log=False))
    assert bad["reason"] == "delivery_disabled"
    assert service.probe_token(org, "other") != service.probe_token(org, pid)

    # A changed page that passes every check is published automatically.
    env["html"] = PAGE.replace("14-day", "30-day")
    chk = c.post(b + f"/pages/{page_id}/check").json()
    assert chk["result"] == "recompiled_published"
    assert c.post(b + f"/pages/{page_id}/check").json()["result"] == "unchanged"

    # A page that turns noindex fails a safety check: it is never approved or published, and the live version is not served.
    env["html"] = PAGE.replace("<title>", '<meta name="robots" content="noindex"><title>').replace("30-day", "21-day")
    chk = c.post(b + f"/pages/{page_id}/check").json()
    assert chk["result"] == "recompiled_pending_review"
    v = c.get(b + f"/versions/{chk['version_id']}").json()
    assert v["status"] == "failed_validation" and next(x for x in v["validation"]["checks"] if x["code"] == "indexable")["status"] == "fail"
    assert c.post(b + f"/versions/{chk['version_id']}/approve", json={}).status_code == 409
    assert asyncio.run(service.decide(org, pid, "https://acmecrm.in/pricing", "curl", "1", probe=service.probe_token(org, pid), log=False))["reason"] == "parity_drift"

    # The page disappears: recorded, and nothing new is compiled.
    env["status"] = 404
    assert c.post(b + f"/pages/{page_id}/check").json()["result"] == "source_gone"
    assert c.get(b + "/review").json()["versions"][0]["status"] == "failed_validation"
    assert any(e["kind"] == "source_gone" for e in c.get(b + "/events").json()["events"])

    # Invalidation: not served until the next successful check.
    env["status"] = 200
    env["html"] = PAGE.replace("14-day", "30-day")
    c.post(b + f"/pages/{page_id}/check")
    probe = service.probe_token(org, pid)
    assert asyncio.run(service.decide(org, pid, "https://acmecrm.in/pricing", "curl", "1", probe=probe, log=False))["decision"] == "serve"
    assert c.post(b + f"/pages/{page_id}/invalidate").json()["action"] == "invalidate"
    assert asyncio.run(service.decide(org, pid, "https://acmecrm.in/pricing", "curl", "1", probe=probe, log=False))["reason"] == "stale"
    assert c.post(b + f"/pages/{page_id}/check").json()["result"] == "unchanged"
    assert asyncio.run(service.decide(org, pid, "https://acmecrm.in/pricing", "curl", "1", probe=probe, log=False))["decision"] == "serve"

    # A pause stops delivery immediately.
    c.patch(b + f"/pages/{page_id}", json={"status": "paused"})
    assert asyncio.run(service.decide(org, pid, "https://acmecrm.in/pricing", "curl", "1", probe=service.probe_token(org, pid), log=False))["reason"] == "page_paused"


def test_weak_pages_first_audit_issues_and_page_performance(env, monkeypatch):
    from types import SimpleNamespace

    from app.ai_visibility import store as av
    from app.main import app
    from app.orchestration.orchestrator import orchestrator
    from app.workspace import competitive

    crawl = [SimpleNamespace(url=u, final_url=u, title=t, status_code=200, word_count=300) for u, t in (
        ("https://acmecrm.in/about", "About"), ("https://acmecrm.in/pricing", "Pricing"), ("https://acmecrm.in/blog", "Blog"))]
    report = {"findings": [
        {"title": "Missing FAQ markup", "severity": "high", "affected_urls": ["https://acmecrm.in/pricing"]},
        {"title": "Thin content", "severity": "medium", "affected_urls": ["https://acmecrm.in/pricing", "https://acmecrm.in/blog"]},
        {"title": "Fixed already", "severity": "critical", "status": "RESOLVED", "affected_urls": ["https://acmecrm.in/about"]}]}
    monkeypatch.setattr(service, "_latest_audit", lambda org, project: "run_audit_1")
    monkeypatch.setattr(orchestrator.repository, "load_crawl_pages", lambda aid: crawl)
    monkeypatch.setattr(competitive, "_load_report", lambda org, aid: report)

    c = TestClient(app)
    _signup(c)
    pid = c.post("/api/v1/projects", json={"primary_domain": "acmecrm.in"}).json()["project_id"]
    b = f"/api/v1/projects/{pid}/agent-pages"
    cands = c.get(b + "/candidates").json()["candidates"]
    assert [x["url"] for x in cands] == ["https://acmecrm.in/pricing", "https://acmecrm.in/blog", "https://acmecrm.in/about"]
    assert cands[0]["findings"] == 2 and cands[0]["top_issues"][0] == "Missing FAQ markup" and cands[2]["findings"] == 0

    page_id = c.post(b + "/pages", json={"urls": ["https://acmecrm.in/pricing"]}).json()["added"][0]["page_id"]
    assert [f["title"] for f in c.get(b + f"/pages/{page_id}").json()["audit"]["findings"]] == ["Missing FAQ markup", "Thin content"]
    assert "https://acmecrm.in/pricing" not in [x["url"] for x in c.get(b + "/candidates").json()["candidates"]]

    perf = c.get(b + f"/pages/{page_id}/performance").json()
    assert perf["first_published_at"] is None and perf["ai_citations"]["status"] == "NOT_MEASURED"

    v = c.post(b + f"/pages/{page_id}/compile", json={}).json()
    c.post(b + f"/versions/{v['version_id']}/approve", json={})
    c.post(b + f"/versions/{v['version_id']}/publish")
    service.store.log_delivery(c.get(b + f"/pages/{page_id}").json()["org_id"], pid, page_id, "GPTBot", "verified", "serve", "served")
    obs = [{"observation_id": f"o{i}", "status": "SUCCESS", "observed_at": t} for i, t in
           enumerate(["2020-01-01T00:00:00", "2020-01-02T00:00:00", "2999-01-01T00:00:00", "2999-01-02T00:00:00"])]
    cites = [{"observation_id": "o2", "engine_key": "chatgpt", "observed_at": "2999-01-01T00:00:00",
              "url": "https://acmecrm.in/pricing?utm=x", "canonical_url": "https://acmecrm.in/pricing"},
             {"observation_id": "o3", "engine_key": "perplexity", "observed_at": "2999-01-02T00:00:00",
              "url": "https://acmecrm.in/blog", "canonical_url": "https://acmecrm.in/blog"}]
    monkeypatch.setattr(av, "query_observations", lambda org, pid, since=None: obs)
    monkeypatch.setattr(av, "query_citations", lambda org, pid, since=None, domains=None: cites)
    perf = c.get(b + f"/pages/{page_id}/performance").json()
    assert perf["first_published_at"] and perf["delivery"]["served"] == 1 and perf["delivery"]["by_bot"]["GPTBot"]["served"] == 1
    ac = perf["ai_citations"]
    assert ac["citations"] == 1 and ac["engines"] == {"chatgpt": 1}
    assert ac["before"] == {"value": 0.0, "numerator": 0, "denominator": 2, "status": "MEASURED"}
    assert ac["after"] == {"value": 50.0, "numerator": 1, "denominator": 2, "status": "MEASURED"}
    assert perf["tokens_saved_per_request"] > 0
