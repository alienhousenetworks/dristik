"""Custom reports: structured sections, formatted HTML, highlights, cache-only research, PDF route."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.connectors import gateway

SERPS = {
    "best crm": [{"type": "organic", "rank_group": 4, "domain": "acme.io", "url": "https://acme.io/crm"},
                 {"type": "ai_overview", "references": [{"domain": "g2.com", "url": "https://g2.com/crm"}]}],
    "crm pricing": [{"type": "organic", "rank_group": 2, "domain": "rival.com", "url": "https://rival.com/p"}],
}
CALLS: list = []


class FakeResponse:
    status_code = 200

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    CALLS.clear()

    def fake_post(org_id, path, payload, timeout=20.0):
        CALLS.append(path)
        gateway.charge(org_id, "dataforseo", path, gateway.BYOK)
        items = SERPS.get(payload[0].get("keyword"), [])
        return FakeResponse({"tasks": [{"status_code": 20000, "result": [{"items": items}]}]})

    import app.connectors.dataforseo.dataforseo_provider as dfs
    monkeypatch.setattr(dfs, "dataforseo_post", fake_post)
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Rep Owner", "email": f"rep_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Rep {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c


def _project(c):
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival.com"}]})
    c.post(f"/api/v1/projects/{pid}/keywords", json={"keywords": list(SERPS), "country": "US"})
    c.patch(f"/api/v1/projects/{pid}/keywords", json={"keywords": [{"keyword": k, "country": "US"} for k in SERPS], "tracked": True})
    c.post(f"/api/v1/projects/{pid}/rankings/check")
    return pid


def test_catalog_lists_new_widgets(client):
    pid = _project(client)
    ids = {w["widget_id"] for w in client.get(f"/api/v1/projects/{pid}/reports/custom").json()["widget_catalog"]}
    assert {"seo.keywords", "seo.backlinks", "geo.ai_search", "geo.pr_prospects", "monitoring.alerts", "usage.costs"} <= ids


def test_report_sections_are_structured_and_formatted(client):
    pid = _project(client)
    widgets = ["seo.position_tracking", "geo.ai_search", "seo.keywords", "seo.backlinks", "geo.pr_prospects"]
    rid = client.post(f"/api/v1/projects/{pid}/reports/custom",
                      json={"name": "Monthly", "widgets": widgets, "period_days": 28}).json()["report_id"]
    calls_before = len(CALLS)
    run = client.post(f"/api/v1/projects/{pid}/reports/custom/{rid}/run", json={"send_email": False}).json()
    assert len(CALLS) == calls_before  # reports never call paid providers

    by = {s["widget_id"]: s for s in run["sections"]}
    pos = by["seo.position_tracking"]
    assert pos["status"] == "OBSERVED"
    tiles = {k["label"]: k["value"] for k in pos["kpis"]}
    assert tiles["Top 3 / Top 10"] == "0 / 1" and tiles["AI Overviews citing you"] == "0 / 1"
    kw_rows = {r["keyword"]: r for r in pos["tables"][0]["rows"]}
    assert kw_rows["best crm"]["position"] == 4 and kw_rows["crm pricing"]["position"] == ">100"

    ai = by["geo.ai_search"]
    assert ai["status"] == "OBSERVED" and ai["tables"][0]["rows"][0] == {"domain": "g2.com", "answers": 1, "who": "third party"}
    assert by["seo.keywords"]["kpis"][0] == {**by["seo.keywords"]["kpis"][0], "label": "Saved keywords", "value": 2}
    assert by["seo.backlinks"]["status"] == "NOT_MEASURED" and by["seo.backlinks"]["reason"]  # cache miss, no spend
    assert by["geo.pr_prospects"]["tables"][0]["rows"][0]["domain"] == "g2.com"

    html = run["html"]
    assert "<pre" not in html and "Position tracking" in html and "best crm" in html
    assert "Highlights" in html and "No data yet for: Backlink profile" in html


def test_unknown_widget_rejected_and_failing_section_isolated(client, monkeypatch):
    pid = _project(client)
    assert client.post(f"/api/v1/projects/{pid}/reports/custom", json={"name": "xx", "widgets": ["nope"]}).status_code == 400
    from app.reports import sections

    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setitem(sections.BUILDERS, "seo.keywords", ("Keyword portfolio", "SEO", boom))
    rid = client.post(f"/api/v1/projects/{pid}/reports/custom",
                      json={"name": "xx", "widgets": ["seo.keywords", "seo.position_tracking"]}).json()["report_id"]
    run = client.post(f"/api/v1/projects/{pid}/reports/custom/{rid}/run", json={"send_email": False}).json()
    statuses = [s["status"] for s in run["sections"]]
    assert statuses == ["FAILED", "OBSERVED"]


def test_pdf_route(client, monkeypatch):
    pid = _project(client)
    rid = client.post(f"/api/v1/projects/{pid}/reports/custom", json={"name": "Exec", "widgets": ["seo.keywords"]}).json()["report_id"]
    from app.reporting.engines import pdf_renderer

    async def fake_pdf(cls, html):
        assert "Keyword portfolio" in html
        return b"%PDF-1.7 fake"
    monkeypatch.setattr(pdf_renderer.ProgressivePDFRenderer, "render_pdf", classmethod(fake_pdf))
    r = client.get(f"/api/v1/projects/{pid}/reports/custom/{rid}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and "Exec-acme.io.pdf" in r.headers["content-disposition"]

    async def none_pdf(cls, html):
        return None
    monkeypatch.setattr(pdf_renderer.ProgressivePDFRenderer, "render_pdf", classmethod(none_pdf))
    assert client.get(f"/api/v1/projects/{pid}/reports/custom/{rid}/pdf").status_code == 503
