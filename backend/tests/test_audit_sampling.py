"""The in-depth audit reads the pages the whole-site crawl says matter, and carries site-wide defects."""
from app.crawl import audit_sampling, site_index
from app.crawl_orchestration import DeepCrawlStore
from app.domain.enums import PatchRiskLevel
from app.remediation.patch_engine import UniversalPatchEngine

ORIGIN = "https://shop.example"
KEY = ORIGIN + "/"  # the deep-crawl worker records pages under the job's normalised origin


def _sig(title, words=600, h1=1, body=None):
    return {"title": title, "meta_description": f"About {title}", "h1_count": h1, "h1": title, "word_count": words,
            "content_hash": body or title, "noindex": 0}


def _seed(tmp_path):
    store = DeepCrawlStore(str(tmp_path / "c.sqlite"))
    store.create_job("job1", "org1", ORIGIN, 100, 5)
    with store._connect() as db:
        db.execute("UPDATE deep_crawl_jobs SET status='COMPLETED' WHERE job_id='job1'")
        for i in range(30):
            site_index.record_page(db, "org1", KEY, "job1", f"{ORIGIN}/p{i}", http_status=200, final_url=None,
                                   content_type="text/html", signals=_sig(f"Page {i}"))
        # Two pages share a title: a site-wide defect.
        site_index.record_page(db, "org1", KEY, "job1", f"{ORIGIN}/dup-a", http_status=200, final_url=None,
                               content_type="text/html", signals=_sig("Same title", body="a"))
        site_index.record_page(db, "org1", KEY, "job1", f"{ORIGIN}/dup-b", http_status=200, final_url=None,
                               content_type="text/html", signals=_sig("Same title", body="b"))
        site_index.record_page(db, "org1", KEY, "job1", f"{ORIGIN}/gone", http_status=404, final_url=None,
                               content_type="text/html", signals={})
        site_index.mark_sitemap(db, "org1", KEY, [(f"{ORIGIN}/p3", "2026-12-10"), (f"{ORIGIN}/p4", "2026-11-01")])
    return store


def test_plan_puts_traffic_defect_and_sitemap_pages_first(tmp_path):
    store = _seed(tmp_path)
    demand = {f"{ORIGIN}/p17": {"clicks": 900, "impressions": 20000}, f"{ORIGIN}/p9": {"clicks": 300, "impressions": 5000}}
    plan = audit_sampling.plan_for_audit("org1", "https://www.shop.example/", budget=10, store=store, page_demand=demand)
    urls = plan["urls"]
    assert plan["job_id"] == "job1" and 0 < len(urls) <= 6  # at most 60% of the budget; the rest stays for template sampling
    assert urls[0] == f"{ORIGIN}/p17"
    assert f"{ORIGIN}/p9" in urls and f"{ORIGIN}/p3" in urls
    assert f"{ORIGIN}/dup-a" in urls or f"{ORIGIN}/dup-b" in urls
    assert f"{ORIGIN}/gone" not in urls
    reasons = {s["url"]: s["reasons"] for s in plan["sample"]}
    assert "traffic" in reasons[f"{ORIGIN}/p17"]
    keys = {f["key"] for f in plan["site_findings"]}
    assert {"duplicate_title", "broken_pages"} <= keys


def test_no_deep_crawl_means_no_plan(tmp_path):
    store = DeepCrawlStore(str(tmp_path / "c.sqlite"))
    plan = audit_sampling.plan_for_audit("org1", ORIGIN, budget=10, store=store, page_demand={})
    assert plan["urls"] == [] and plan["job_id"] is None


def test_site_findings_reach_the_fix_queue_without_guessed_markup(tmp_path):
    store = _seed(tmp_path)
    plan = audit_sampling.plan_for_audit("org1", ORIGIN, budget=10, store=store, page_demand={})
    findings = audit_sampling.as_findings(plan["site_findings"], plan["job_id"])
    by_id = {f.finding_id: f for f in findings}
    assert "site_duplicate_title" in by_id and by_id["site_duplicate_title"].affected_urls
    assert by_id["site_broken_pages"].evidence_refs == ["deep_crawl:job1"]

    patches = UniversalPatchEngine().generate_patches(findings, website_url=ORIGIN + "/", pages=[])
    by_finding = {p.finding_id: p for p in patches}
    broken = by_finding["site_broken_pages"]
    assert "Redirect" in broken.title  # broken pages get the redirect fix
    if "site_orphan_pages" in by_finding:
        orphan = by_finding["site_orphan_pages"]
        assert orphan.is_blocked and orphan.after_snippet == "" and orphan.risk_level != PatchRiskLevel.SAFE_AUTO


def test_deep_crawl_renders_javascript_shells_and_flags_js_only_content(tmp_path, monkeypatch):
    import asyncio

    import httpx

    from app.api.routes.audits import deep_crawls as dc

    store = DeepCrawlStore(str(tmp_path / "c.sqlite"))
    monkeypatch.setattr(dc, "_store", lambda: store)
    monkeypatch.setattr(dc, "is_public_http_target", lambda u: True)
    O = "https://spa.example"
    shell = ('<html><head><title>App</title></head><body><div id="root"></div>'
             '<script src="/a.js"></script><script src="/b.js"></script><script src="/c.js"></script>'
             '<script src="/d.js"></script></body></html>')
    static = "<html><head><title>About us</title></head><body><h1>About us</h1><p>" + "word " * 400 + "</p></body></html>"

    def handler(req: httpx.Request):
        path = req.url.path
        if path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        if path in ("/", "/pricing"):
            return httpx.Response(200, text=shell, headers={"content-type": "text/html"})
        if path == "/about":
            return httpx.Response(200, text=static, headers={"content-type": "text/html"})
        return httpx.Response(404, text="nope", headers={"content-type": "text/html"})

    rendered = {
        f"{O}/": '<html><head><title>Spa home</title></head><body><h1>Home</h1><p>' + "real " * 300
                 + '</p><a href="/pricing">Pricing</a><a href="/about">About</a></body></html>',
        f"{O}/pricing": '<html><head><title>Pricing</title></head><body><h1>Pricing</h1><p>' + "plan " * 250 + "</p></body></html>",
    }
    renders = []

    async def fake_render(url):
        renders.append(url)
        return rendered.get(url), None if url in rendered else "boom"

    real = httpx.AsyncClient
    monkeypatch.setattr(dc.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(dc, "_render", fake_render)

    store.create_job("j1", "org", O, 100, 5)
    asyncio.run(dc._worker("j1", "org"))
    assert set(renders) == {f"{O}/", f"{O}/pricing"}  # only the shells; /about is static HTML
    origin = store.get_job("j1", "org")["origin_url"]
    with store._connect() as db:
        rows = {r["url"]: dict(r) for r in db.execute("SELECT * FROM site_pages WHERE last_job_id='j1'")}
        out = site_index.site_findings(db, "org", origin, "j1")
    # /pricing was reached only through a link that exists after rendering.
    assert rows[f"{O}/pricing"]["render_mode"] == "rendered" and rows[f"{O}/pricing"]["title"] == "Pricing"
    assert rows[f"{O}/about"]["render_mode"] == "static"
    js_only = {f["key"]: f for f in out["findings"]}["js_only_content"]
    assert set(js_only["examples"]) == {f"{O}/", f"{O}/pricing"}
    assert out["pages_rendered"] == 2


def test_render_budget_is_bounded_per_job(tmp_path, monkeypatch):
    import asyncio

    import httpx

    from app.api.routes.audits import deep_crawls as dc

    store = DeepCrawlStore(str(tmp_path / "c.sqlite"))
    monkeypatch.setattr(dc, "_store", lambda: store)
    monkeypatch.setattr(dc, "is_public_http_target", lambda u: True)
    monkeypatch.setattr(dc, "MAX_RENDERED_PER_JOB", 1)
    O = "https://spa2.example"
    links = "".join(f'<a href="/p{i}">p</a>' for i in range(4))
    shell = (f'<html><body><div id="root"></div>{links}<script></script><script></script><script></script>'
             '<script></script></body></html>')

    def handler(req):
        if req.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nAllow: /")
        return httpx.Response(200, text=shell, headers={"content-type": "text/html"})

    calls = []

    async def fake_render(url):
        calls.append(url)
        return None, "browser_unavailable"

    real = httpx.AsyncClient
    monkeypatch.setattr(dc.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(dc, "_render", fake_render)
    store.create_job("j1", "org", O, 100, 3)
    asyncio.run(dc._worker("j1", "org"))
    assert len(calls) == 1
    with store._connect() as db:
        modes = [r["render_mode"] for r in db.execute("SELECT render_mode FROM site_pages WHERE last_job_id='j1'")]
    assert modes.count("render_failed") == 1 and modes.count("static") == 4
