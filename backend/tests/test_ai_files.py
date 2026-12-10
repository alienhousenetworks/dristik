"""Smart llms.txt and AI Robots Manager: policy, selection, generation, review, deploy, validation, rollback. No network."""
from __future__ import annotations

import asyncio
import base64
import json
import re
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai_files import deploy, livecheck, llms, robots_policy as rp, service

LIVE_ROBOTS = """# Acme robots
User-agent: *
Disallow: /admin/
Disallow: /cart

User-agent: GPTBot
User-agent: LegacyBot
Disallow: /

Sitemap: https://acmecrm.io/sitemap.xml
"""
SITEMAP = """<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://acmecrm.io/</loc><lastmod>2026-11-20</lastmod></url>
<url><loc>https://acmecrm.io/pricing</loc><lastmod>2026-11-01</lastmod></url>
<url><loc>https://acmecrm.io/docs/start</loc></url>
</urlset>"""


def _page(url, title, words=600, **kw):
    return {"url": url, "status_code": 200, "title": title, "meta_description": f"{title} for Acme CRM teams.",
            "h1": [title], "word_count": words, "schema_types": kw.pop("schema_types", []),
            "body_text": kw.pop("body_text", f"{title}. Acme CRM helps sales teams close deals. " * 20), **kw}


PAGES = [
    _page("https://acmecrm.io/", "Acme CRM", schema_types=["Organization"]),
    _page("https://acmecrm.io/pricing", "Pricing"),
    _page("https://acmecrm.io/docs/start", "Getting started"),
    _page("https://acmecrm.io/products/crm", "Acme CRM product"),
    _page("https://acmecrm.io/blog/post?utm_source=x", "Blog post"),
    _page("https://acmecrm.io/account/settings", "Account settings"),
    _page("https://acmecrm.io/tag/news", "News tag"),
    _page("https://acmecrm.io/old-pricing", "Pricing", canonical_url="https://acmecrm.io/pricing"),
    _page("https://acmecrm.io/thin", "Thin page", words=40),
    _page("https://acmecrm.io/secret", "Leaky", body_text="key sk_live_abcdefghijklmnopqrstuv"),
    _page("https://acmecrm.io/hidden", "Hidden", robots_meta="noindex, follow"),
    _page("https://acmecrm.io/terms", "Terms of service"),
    _page("https://acmecrm.io/missing", "Gone", status_code=404),
]


# ------------------------------------------------------------------------------ robots policy
def test_import_splits_mixed_groups_and_round_trips():
    p = rp.import_existing(LIVE_ROBOTS)
    assert p["crawlers"]["GPTBot"] == {"mode": "block"} and p["sitemaps"] == ["https://acmecrm.io/sitemap.xml"]
    assert "LegacyBot" in p["base"] and "GPTBot" not in p["base"] and "Sitemap" not in p["base"]
    p["crawlers"]["OAI-SearchBot"] = {"mode": "allow"}
    text = rp.render(rp.normalise(p), "v1")
    assert rp.render(rp.normalise(rp.import_existing(text)), "v1") == text


def test_managed_groups_keep_the_rules_for_all_crawlers():
    p = rp.import_existing(LIVE_ROBOTS)
    p["crawlers"]["OAI-SearchBot"] = {"mode": "allow"}
    p["global_disallow"] = ["/account/"]
    text = rp.render(rp.normalise(p))
    assert rp.evaluate_robots(text, "/admin/x", "OAI-SearchBot").allowed is False  # * rule repeated
    assert rp.evaluate_robots(text, "/account/x", "OAI-SearchBot").allowed is False
    assert rp.evaluate_robots(text, "/pricing", "OAI-SearchBot").allowed is True
    p["inherit_default_rules"] = False
    n = rp.normalise(p)
    t2 = rp.render(n)
    assert rp.evaluate_robots(t2, "/admin/x", "OAI-SearchBot").allowed is True
    assert "star_rules_dropped" in {c["code"] for c in rp.conflicts(n, t2)}


def test_normalise_rejects_injection_and_duplicates():
    p = rp.empty_policy()
    with pytest.raises(rp.PolicyError):
        rp.normalise({**p, "crawlers": {"GPTBot": {"mode": "restrict", "disallow": ["/x\nUser-agent: *\nDisallow: /"]}}})
    with pytest.raises(rp.PolicyError):
        rp.normalise({**p, "crawlers": {"NotABot": {"mode": "block"}}})
    with pytest.raises(rp.PolicyError):
        rp.normalise({**p, "base": "User-agent: GPTBot\nDisallow: /\n"})  # would make two GPTBot groups
    with pytest.raises(rp.PolicyError):
        rp.normalise({**p, "custom_agents": [{"token": "bad token", "mode": "block"}]})
    ok = rp.normalise({**p, "custom_agents": [{"token": "ExampleBot", "mode": "block"}]})
    assert "User-agent: ExampleBot\nDisallow: /" in rp.render(ok)


def test_syntax_validation_and_conflicts():
    bad = "Disallow: /x\nUser-agent: *\nDisalow: /y\nAllow: nope\nSitemap: /sitemap.xml\nNoindex: /z\n"
    v = rp.validate_syntax(bad)
    msgs = " ".join(i["message"] for i in v["issues"])
    assert not v["valid"] and "before any User-agent" in msgs and "Disallow?" in msgs and "must start with" in msgs
    assert "absolute URL" in msgs and "Noindex" in msgs
    p = rp.empty_policy()
    p["crawlers"].update({"OAI-SearchBot": {"mode": "block"}, "GPTBot": {"mode": "allow"}, "Googlebot": {"mode": "block"},
                          "Google-Extended": {"mode": "block"}, "PerplexityBot": {"mode": "restrict", "disallow": ["/docs/"]}})
    n = rp.normalise(p)
    codes = {c["code"]: c["severity"] for c in rp.conflicts(n, rp.render(n), llms_urls=["https://acmecrm.io/docs/start"])}
    assert codes["search_engine_blocked"] == "error" and codes["search_blocked_training_allowed"] == "warning"
    assert codes["google_extended_scope"] == "info" and codes["llms_links_blocked"] == "warning"
    m = {r["token"]: r for r in rp.matrix(rp.render(n), ["/docs/start", "/pricing"])}
    assert m["OAI-SearchBot"]["access"] == "blocked" and m["PerplexityBot"]["access"] == "partial"
    assert m["ClaudeBot"]["source"] == "inherits User-agent: *"


# ------------------------------------------------------------------------------ selection and llms.txt
def _select(**kw):
    return llms.select(PAGES, own_hosts={"acmecrm.io"}, brand={"brand_name": "Acme CRM", "official_description": "CRM for sales teams.",
                                                              "products": ["Acme CRM"], "services": []},
                       sitemap_lastmod={"acmecrm.io/": "2026-11-20", "acmecrm.io/pricing": "2026-11-01"},
                       citations={"acmecrm.io/pricing": 3}, overrides=kw.pop("overrides", {}), **kw)


def test_selection_excludes_with_reasons_and_ranks():
    sel = _select()
    by = {r["url"]: r for r in sel["rows"]}
    assert by["https://acmecrm.io/"]["included"] and by["https://acmecrm.io/"]["type"] == "home"
    assert by["https://acmecrm.io/pricing"]["score"]["citations"] == 3 and by["https://acmecrm.io/pricing"]["included"]
    expect = {"https://acmecrm.io/blog/post?utm_source=x": "parameterised", "https://acmecrm.io/account/settings": "private",
              "https://acmecrm.io/tag/news": "irrelevant", "https://acmecrm.io/old-pricing": "canonicalised",
              "https://acmecrm.io/thin": "thin", "https://acmecrm.io/secret": "sensitive", "https://acmecrm.io/hidden": "noindex",
              "https://acmecrm.io/missing": "http_error"}
    for url, reason in expect.items():
        assert not by[url]["included"] and reason in by[url]["reasons"], (url, by[url]["reasons"])
    assert by["https://acmecrm.io/terms"]["optional"]  # legal pages go to ## Optional
    ranks = [r["url"] for r in sel["rows"] if r["included"]]
    assert ranks.index("https://acmecrm.io/") < ranks.index("https://acmecrm.io/docs/start")
    # The customer's review wins.
    sel2 = _select(overrides={"acmecrm.io/docs/start": {"include": False}, "acmecrm.io/thin": {"include": True, "title": "Short"}})
    by2 = {r["url"]: r for r in sel2["rows"]}
    assert not by2["https://acmecrm.io/docs/start"]["included"] and "excluded_by_you" in by2["https://acmecrm.io/docs/start"]["reasons"]
    assert by2["https://acmecrm.io/thin"]["included"] and by2["https://acmecrm.io/thin"]["title"] == "Short"
    # A page AI search crawlers may not fetch is left out.
    sel3 = _select(robots_txt="User-agent: *\nDisallow: /docs/\n", ai_search_agents=["OAI-SearchBot", "PerplexityBot"])
    assert "blocked_for_ai_search" in {r["url"]: r for r in sel3["rows"]}["https://acmecrm.io/docs/start"]["reasons"]


def test_render_and_validate_llms_files():
    sel = _select()
    head = llms.header({"brand_name": "Acme CRM", "official_description": "CRM for sales teams.", "products": ["Acme CRM"]}, {}, None)
    text = llms.render_llms(head, sel["rows"])
    assert text.startswith("# Acme CRM\n\n> CRM for sales teams.") and "## Pricing\n- [Pricing](https://acmecrm.io/pricing)" in text
    assert "## Optional" in text and "account/settings" not in text and "sk_live" not in text
    assert llms.validate(text, {"acmecrm.io"})["valid"]
    full, stats = llms.render_llms_full(head, sel["rows"], {r["url"]: r["body_text"] for r in PAGES})
    assert "Source: https://acmecrm.io/pricing" in full and stats["pages"] >= 4
    assert llms.validate(full, {"acmecrm.io"}, full=True)["valid"]
    assert not llms.validate("<!doctype html><p>404</p>", {"acmecrm.io"})["valid"]


# ------------------------------------------------------------------------------ deploy adapters
def test_instructions_never_embed_a_key():
    rel = {"robots_txt": rp.render(rp.normalise(rp.import_existing(LIVE_ROBOTS))), "llms_txt": "# A\n", "llms_full_txt": None}
    for t in deploy.TARGETS:
        out = deploy.instructions(t, "https://api.dristik.test", rel, {})
        assert out["steps"] and not re.search(r"aif_[A-Za-z0-9_-]{30,}", out["code"])
    assert "llms-full.txt" not in deploy.instructions("cloudflare_worker", "https://x", rel, {})["code"]
    assert "BEGIN Dristik" in deploy.instructions("shopify", "https://x", rel, {})["code"]


def test_github_pull_request_flow(monkeypatch):
    from app.connectors.base.models import ConnectorCredentials
    from app.connectors.store import connector_store
    from app.domain.enums import ConnectorType

    class Integ:
        repository = "acme/site"

    monkeypatch.setattr(connector_store, "get_integration_for_org", lambda iid, org: Integ() if org == "org1" else None)
    monkeypatch.setattr(connector_store, "get_credentials",
                        lambda iid: ConnectorCredentials(provider=ConnectorType.GITHUB, github_token="t", repository="acme/site"))
    calls = []
    existing = base64.b64encode(b"old robots").decode()

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        if req.url.path.endswith("/git/ref/heads/main"):
            return httpx.Response(200, json={"object": {"sha": "abc"}})
        if req.url.path.endswith("/git/refs"):
            return httpx.Response(201, json={})
        if req.method == "GET" and "/contents/" in req.url.path:
            return httpx.Response(200, json={"sha": "s1", "content": existing}) if "robots" in req.url.path else httpx.Response(404)
        if req.method == "PUT":
            body = json.loads(req.content)
            assert body["branch"].startswith("dristik/ai-files-v3") and (("sha" in body) == ("robots" in req.url.path))
            return httpx.Response(201, json={})
        if req.url.path.endswith("/pulls"):
            return httpx.Response(201, json={"html_url": "https://github.com/acme/site/pull/9", "number": 9})
        return httpx.Response(500)

    rel = {"release_id": "aifr_0123456789abcdef", "version_no": 3, "robots_txt": "User-agent: *\nDisallow:\n",
           "llms_txt": "# Acme\n", "llms_full_txt": None, "checks": {}}
    cfg = {"enabled": True, "integration_id": "i1", "paths": {"robots_txt": "public/robots.txt", "llms_txt": "public/llms.txt"}}

    async def run(org):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as h:
            return await deploy.push("github_pr", cfg, org=org, release=rel, action="publish", api="https://x", http=h)

    status, detail = asyncio.run(run("org1"))
    assert status == "pr_opened" and detail["pr_number"] == 9 and {f["path"] for f in detail["files"]} == {"public/robots.txt", "public/llms.txt"}
    assert ("PUT", "/repos/acme/site/contents/public/robots.txt") in calls
    assert asyncio.run(run("org2"))[0] == "failed"  # another tenant's connection is never used


def test_webhook_is_signed(monkeypatch):
    import app.core.security.ssrf as ssrf

    monkeypatch.setattr(ssrf, "is_safe_url", lambda url, *a, **k: (True, ""))
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["sig"], seen["body"] = req.headers.get("x-dristik-signature"), req.content
        return httpx.Response(204)

    rel = {"release_id": "aifr_1", "version_no": 1, "robots_txt": "User-agent: *\nDisallow:\n", "llms_txt": None, "llms_full_txt": None}

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as h:
            return await deploy._webhook("https://hooks.example.com/x", "s3cret", rel, "rollback", "https://api", h)

    status, detail = asyncio.run(run())
    assert status == "notified" and detail["event"] == "ai_files.rollback"
    assert seen["sig"] == deploy.sign("s3cret", seen["body"]) and set(json.loads(seen["body"])["files"]) == {"robots.txt"}


# ------------------------------------------------------------------------------ the whole lifecycle through the API
@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    files = {"https://acmecrm.io/robots.txt": (200, LIVE_ROBOTS, "text/plain"),
             "https://acmecrm.io/sitemap.xml": (200, SITEMAP, "application/xml")}
    for p in PAGES:
        files.setdefault(p["url"].split("?")[0], (p.get("status_code", 200),
                         f'<html><head><link rel="canonical" href="{p["url"].split("?")[0]}"></head><body>x</body></html>', "text/html"))

    async def fake_fetch(url):
        status, body, ctype = files.get(url, (404, "<html>not found</html>", "text/html"))
        return status, url, body, {"content-type": ctype}

    monkeypatch.setattr(livecheck, "_default_fetch", fake_fetch)
    monkeypatch.setattr(service, "_crawl", lambda org, project: {"analysis_id": "an_1", "pages": PAGES})
    return files


def test_generate_review_publish_validate_drift_and_rollback(site):
    from app.main import app

    c = TestClient(app)
    assert c.post("/api/v1/auth/signup", json={"full_name": "Owner", "email": f"aif_{uuid.uuid4().hex[:8]}@example.com",
                                               "password": "OwnerPass1", "organization_name": f"AIF {uuid.uuid4().hex[:6]}"}).status_code == 200
    pid = c.post("/api/v1/projects", json={"primary_domain": "acmecrm.io"}).json()["project_id"]
    b = f"/api/v1/projects/{pid}/ai-files"

    pol = c.get(b + "/policy").json()
    assert pol["source"] == "live_robots" and pol["policy"]["crawlers"]["GPTBot"]["mode"] == "block"
    policy = pol["policy"]
    policy["crawlers"]["OAI-SearchBot"] = {"mode": "allow"}
    policy["crawlers"]["ClaudeBot"] = {"mode": "block"}
    prev = c.post(b + "/policy/preview", json={"policy": policy}).json()
    assert prev["syntax"]["valid"] and "User-agent: OAI-SearchBot" in prev["robots_txt"]
    assert c.post(b + "/policy/preview", json={"policy": {**policy, "global_disallow": ["no-slash"]}}).status_code == 400

    r1 = c.post(b + "/releases", json={"policy": policy, "note": "first"}).json()
    assert r1["status"] == "draft" and r1["version_no"] == 1 and not r1["checks"]["blocking"], r1["checks"]
    assert "# BEGIN Dristik AI crawler policy v1" in r1["robots_txt"] and "Sitemap: https://acmecrm.io/sitemap.xml" in r1["robots_txt"]
    assert "https://acmecrm.io/pricing" in r1["llms_txt"] and "account/settings" not in r1["llms_txt"]
    assert r1["source"]["sitemap_urls"] == 3 and r1["llms_full_txt"].startswith("# ")

    assert c.post(b + f"/releases/{r1['release_id']}/publish").status_code == 409  # review first
    assert c.post(b + f"/releases/{r1['release_id']}/approve", json={}).json()["status"] == "approved"
    pub = c.post(b + f"/releases/{r1['release_id']}/publish").json()
    assert pub["release"]["status"] == "published" and pub["deployments"][0]["target"] == "dristik"

    # Pull endpoint: needs a key, serves the published release.
    assert c.get("/api/v1/ai-files/serve/robots.txt").status_code == 401
    key = c.post(b + "/keys", json={"label": "worker"}).json()["key"]
    s = c.get("/api/v1/ai-files/serve/llms.txt", headers={"x-aif-key": key})
    assert s.status_code == 200 and s.text == r1["llms_txt"] and s.headers["x-ai-files-release"] == r1["release_id"]

    # Not deployed yet: validation reports drift; after deployment it passes and records the release.
    v0 = c.post(b + "/validate").json()
    assert v0["drift"] and v0["status"] == "failed"
    site["https://acmecrm.io/robots.txt"] = (200, r1["robots_txt"].replace("\n", "\r\n"), "text/plain")  # line endings ignored
    site["https://acmecrm.io/llms.txt"] = (200, r1["llms_txt"], "text/plain; charset=utf-8")
    site["https://acmecrm.io/llms-full.txt"] = (200, r1["llms_full_txt"], "text/plain")
    v1 = c.post(b + "/validate").json()
    assert not v1["drift"] and v1["detected_release_id"] == r1["release_id"], [x for x in v1["results"]["checks"] if x["status"] == "fail"]
    assert {x["code"] for x in v1["results"]["checks"]} >= {"reachable", "release", "robots_syntax", "llms_links", "sitemap", "policy_conflicts"}

    # A second release, published, then rolled back.
    policy["crawlers"]["GPTBot"] = {"mode": "allow"}
    r2 = c.post(b + "/releases", json={"policy": policy}).json()
    d = c.get(b + f"/releases/{r1['release_id']}/diff/{r2['release_id']}").json()
    assert {"token": "GPTBot", "from": "block", "to": "allow"} in d["policy_changes"] and d["files"]["robots.txt"]["added"] >= 1
    c.post(b + f"/releases/{r2['release_id']}/approve", json={})
    c.post(b + f"/releases/{r2['release_id']}/publish")
    assert c.get("/api/v1/ai-files/serve/robots.txt", headers={"x-aif-key": key}).headers["x-ai-files-version"] == "2"
    v2 = c.post(b + "/validate").json()
    assert v2["drift"] and any("v1, but v2 is published" in x["detail"] for x in v2["results"]["checks"])
    assert c.post(b + f"/releases/{r2['release_id']}/rollback").status_code == 409  # already live
    rb = c.post(b + f"/releases/{r1['release_id']}/rollback").json()
    assert rb["release"]["status"] == "published" and rb["deployments"][0]["action"] == "rollback"
    assert c.get("/api/v1/ai-files/serve/robots.txt", headers={"x-aif-key": key}).headers["x-ai-files-version"] == "1"
    assert not c.post(b + "/validate").json()["drift"]
    statuses = {r["version_no"]: r["status"] for r in c.get(b + "/releases").json()["releases"]}
    assert statuses == {1: "published", 2: "superseded"}
    assert len(c.get(b + "/validations").json()["validations"]) == 4

    # Settings and targets are validated.
    assert c.put(b + "/settings", json={"targets": {"customer_hosted": {"enabled": True, "webhook_url": "http://127.0.0.1/x"}}}).status_code == 400
    assert c.put(b + "/settings", json={"extra_urls": ["https://evil.example/x"]}).status_code == 400
    st = c.put(b + "/settings", json={"targets": {"cloudflare_worker": {"enabled": True, "mode": "pull"}}}).json()
    assert st["targets"]["cloudflare_worker"] == {"enabled": True, "mode": "pull", "integration_id": None}
    ins = c.get(b + "/deploy/cloudflare_worker/instructions").json()
    assert "AIF_KEY" in ins["code"] and key not in ins["code"]


def test_separate_approver_and_blocking_conflicts(site):
    from app.main import app

    c = TestClient(app)
    c.post("/api/v1/auth/signup", json={"full_name": "Owner", "email": f"aif_{uuid.uuid4().hex[:8]}@example.com",
                                        "password": "OwnerPass1", "organization_name": f"AIF {uuid.uuid4().hex[:6]}"})
    pid = c.post("/api/v1/projects", json={"primary_domain": "acmecrm.io"}).json()["project_id"]
    b = f"/api/v1/projects/{pid}/ai-files"
    policy = c.get(b + "/policy").json()["policy"]
    policy["crawlers"]["Googlebot"] = {"mode": "block"}
    r = c.post(b + "/releases", json={"policy": policy}).json()
    assert r["checks"]["blocking"]
    assert c.post(b + f"/releases/{r['release_id']}/approve", json={}).status_code == 409
    c.put(b + "/settings", json={"require_separate_approver": True})
    assert c.post(b + f"/releases/{r['release_id']}/approve", json={"acknowledge_conflicts": True}).status_code == 403
    assert c.post(b + f"/releases/{r['release_id']}/reject", json={"note": "no"}).json()["status"] == "rejected"
