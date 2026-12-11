"""Workspace modules in the audit book: found by the audited domain, placed in the GEO / AEO / Entity chapters,
honest about modules that are not set up, and part of the PDF cache key. No network."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.agent_pages import bots, service
from tests.test_agent_pages import GPT_UA, PAGE, RANGES
from tests.test_shopping import AI_MODE, CSV

REPORT = {"domain": "acmeshoes.in", "website_url": "https://acmeshoes.in", "findings": []}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setenv("SOURCE_AI_CLASSIFICATION", "0")
    from app.research import client

    def fake_call(org, path, payload, **kw):
        if "ai_mode" in path:
            return {"status": "ESTIMATED", "result": AI_MODE, "fetched_at": "t", "cost_usd": 0.01}
        return {"status": "NOT_CONNECTED", "reason": "Connect DataForSEO", "result": []}

    async def fake_fetch(url, ua=service.HUMAN_UA, extra_headers=None):
        return 200, url, PAGE.replace("acmecrm.in", "acmeshoes.in"), {}

    async def ranges(url):
        return RANGES

    monkeypatch.setattr(client, "call", fake_call)
    monkeypatch.setattr(service, "fetch", fake_fetch)
    monkeypatch.setattr(bots, "_http_json", ranges)
    monkeypatch.setattr(bots, "_ranges", {})


def _setup(c: TestClient) -> tuple:
    assert c.post("/api/v1/auth/signup", json={"full_name": "Book Owner", "email": f"bk_{uuid.uuid4().hex[:8]}@example.com",
                                               "password": "OwnerPass1", "organization_name": f"Book {uuid.uuid4().hex[:6]}"}).status_code == 200
    pid = c.post("/api/v1/projects", json={"primary_domain": "acmeshoes.in"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Acme", "aliases": []})
    s = f"/api/v1/projects/{pid}/shopping"
    src = c.post(s + "/catalog/sources", json={"kind": "csv"}).json()["source_id"]
    c.post(s + f"/catalog/sources/{src}/sync", json={"content": CSV})
    c.post(s + "/prompts", json={"prompt_text": "best running shoes", "country": "IN", "surfaces": ["google_ai_mode_shopping", "amazon_rufus"]})
    c.post(s + "/run", json={})
    a = f"/api/v1/projects/{pid}/agent-pages"
    page_id = c.post(a + "/pages", json={"urls": ["https://acmeshoes.in/pricing"]}).json()["added"][0]["page_id"]
    v = c.post(a + f"/pages/{page_id}/compile", json={}).json()
    org = c.get(a + f"/versions/{v['version_id']}").json()["org_id"]
    return org, pid, a, v["version_id"]


def test_book_includes_workspace_modules_in_the_right_chapters(env):
    from app.main import app
    from app.reports.books.render import render_book_html
    from app.reports.books.workspace_intel import collect, fingerprint, module_states

    c = TestClient(app)
    org, pid, a, vid = _setup(c)
    snap = collect(org, "https://www.acmeshoes.in/")
    assert snap and snap["project_id"] == pid
    states = {m["key"]: m["state"] for m in module_states(snap)}
    assert states["shopping"] == "included" and states["agent_pages"] == "included" and "failed" not in states.values(), snap["modules"]

    geo = render_book_html(REPORT, "GEO", snap)
    assert "Agent Pages for AI crawlers" in geo and "Delivery is off." in geo and "/pricing" in geo
    assert "AI visibility monitoring is not set up for this project." in geo  # honest, not zero
    assert "Continuous AI visibility monitoring" in geo and "AI visibility by country &amp; language" in geo
    aeo = render_book_html(REPORT, "AEO", snap)
    assert "AI shopping surfaces &amp; SKU visibility" in aeo and "Google AI Mode" in aeo
    assert "Unobservable" in aeo and "Amazon Rufus" in aeo and "Acme Runner 2" in aeo
    complete = render_book_html(REPORT, "COMPLETE", snap)
    assert "The Brand Knowledge Vault is not set up for this project." in complete and "AI visibility · perception · sources · Agent Pages" in complete
    # Numbering: the book's own GEO subsections stay 1–7; workspace ones follow; the issue register comes last.
    import re

    nums = [int(m) for m in re.findall(r"<h3>\d+\.(\d+) ", geo.split('id="ch-geo"')[1].split('<section class="chapter">')[0])]
    assert nums == sorted(nums) and len(nums) == len(set(nums))

    # Without a project for the domain, one note explains it and nothing else is added.
    other = render_book_html({**REPORT, "domain": "elsewhere.example", "website_url": "https://elsewhere.example"}, "GEO",
                             collect(org, "https://elsewhere.example"))
    assert "Agent Pages for AI crawlers" not in other
    none = render_book_html(REPORT, "GEO", None)
    assert "Agent Pages for AI crawlers" not in none

    # The PDF cache key follows the data: publishing a version changes the fingerprint.
    before = fingerprint(snap)
    assert fingerprint(collect(org, "https://acmeshoes.in")) == before
    c.post(a + f"/versions/{vid}/approve", json={})
    c.post(a + f"/versions/{vid}/publish")
    assert fingerprint(collect(org, "https://acmeshoes.in")) != before


def test_pdf_endpoint_uses_workspace_snapshot_and_cache_key(env, monkeypatch, tmp_path):
    import asyncio
    from types import SimpleNamespace

    from app.main import app
    from app.reports import pdf_generator
    from app.reports.books import publication_gate

    c = TestClient(app)
    org, pid, _a, _v = _setup(c)
    monkeypatch.setattr(pdf_generator, "_RUNS_ROOT", tmp_path)
    monkeypatch.setattr("app.orchestration.orchestrator.orchestrator.get_run",
                        lambda aid: SimpleNamespace(org_id=org, website_url="https://acmeshoes.in"))
    monkeypatch.setattr(publication_gate, "evaluate_report_book", lambda r, f: SimpleNamespace(blocked=False, blockers=[], fingerprint="x"))
    seen = {}

    async def fake_pdf(report, family, render_fn=None, workspace=None):
        seen["workspace"] = workspace
        return b"%PDF-1.4 test"

    monkeypatch.setattr("app.reports.books.render.render_book_pdf", fake_pdf)
    report = SimpleNamespace(domain="acmeshoes.in", **{k: v for k, v in REPORT.items() if k != "domain"})
    resp = asyncio.run(pdf_generator._render_dristik_book("run_ws_1", report, "geo", "GEO", "pdf", False, False))
    assert resp.status_code == 200 and seen["workspace"]["project_id"] == pid
    cached = list((tmp_path / "run_ws_1" / "books").glob("geo-*.pdf"))
    assert len(cached) == 1 and seen["workspace"]["fingerprint"] in cached[0].name
    html = asyncio.run(pdf_generator._render_dristik_book("run_ws_1", report, "geo", "GEO", "html", False, False))
    assert b"Agent Pages for AI crawlers" in html.body


def test_module_reports_per_module_without_an_audit(env, monkeypatch, tmp_path):
    from app.crawl.browser import BrowserRenderService
    from app.main import app
    from app.reports import module_reports as mr

    c = TestClient(app)
    org, pid, a, vid = _setup(c)
    monkeypatch.setattr(mr, "_ROOT", tmp_path)
    renders = []

    async def fake_render(markup, **kw):
        renders.append(markup)
        return b"%PDF-1.4 module"

    monkeypatch.setattr(BrowserRenderService, "render_pdf", staticmethod(fake_render))
    b = f"/api/v1/projects/{pid}/reports/modules"
    mods = {m["module"] for m in c.get(b).json()["modules"]}
    assert mods == {"ai_visibility", "regional", "sources", "perception", "brand_vault", "journeys", "shopping", "agent_pages", "crawler_telemetry",
                    "readiness", "ai_files", "geo_studio", "attribution", "backlinks"}
    for m in mods:
        h = c.get(f"{b}/{m}", params={"format": "html"})
        assert h.status_code == 200 and "could not be rendered" not in h.text and "acmeshoes.in" in h.text, m
    shop = c.get(f"{b}/shopping", params={"format": "html"}).text
    assert "AI Shopping &amp; Agentic Commerce" in shop and "Acme Runner 2" in shop and "Amazon Rufus" in shop
    assert "is not set up for this project" in c.get(f"{b}/perception", params={"format": "html"}).text

    r1 = c.get(f"{b}/agent_pages", params={"download": "true"})
    assert r1.status_code == 200 and r1.headers["content-type"] == "application/pdf"
    assert 'attachment; filename="acmeshoes.in_agent_pages_report.pdf"' == r1.headers["content-disposition"]
    c.get(f"{b}/agent_pages")
    assert len(renders) == 1  # same data → cached PDF
    c.post(a + f"/versions/{vid}/approve", json={})
    c.post(a + f"/versions/{vid}/publish")
    c.get(f"{b}/agent_pages")
    assert len(renders) == 2 and len(list(tmp_path.rglob("agent_pages-*.pdf"))) == 1  # changed data → new PDF, old one removed

    assert c.get(f"{b}/nope").status_code == 404
    other = TestClient(app)
    other.post("/api/v1/auth/signup", json={"full_name": "Other", "email": f"o_{uuid.uuid4().hex[:8]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"O {uuid.uuid4().hex[:6]}"})
    assert other.get(f"{b}/shopping").status_code == 404
