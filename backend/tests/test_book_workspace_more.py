"""The five later workspace modules in PDFs: readiness, AI files, GEO studio, revenue attribution and backlinks.
Measured data is shown as measured; a module that is not set up says so; revenue follows the BI sensitive-data roles."""
from __future__ import annotations

import re
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.reports import module_reports as mr
from app.reports.books import workspace_sections as ws
from tests.test_book_workspace import REPORT, _setup, env  # noqa: F401 - fixture

PROJECT = {"project_id": "p1", "primary_domain": "acmeshoes.in", "name": "Acme"}

MODULES = {
    "readiness": {
        "overview": {"pages_graded": 3, "average": 61.5, "scoring_version": "1.2",
                     "dimensions": [{"key": "access", "label": "Crawler access", "weight": 20, "average": 80.0},
                                    {"key": "schema", "label": "Structured data", "weight": 15, "average": None}],
                     "lowest": [{"url": "https://acmeshoes.in/returns", "overall": 38.0, "band": "poor", "page_type": "policy", "created_at": "2026-12-01T00:00"}],
                     "queue": {"open_by_priority": {"P1": 1, "P2": 2}}, "actual_citations": {"runs_30d": 0, "runs_citing_you": 0, "rate": None},
                     "model": {"status": "insufficient_data"}},
        "open_recommendations": [{"priority": "P1", "url": "https://acmeshoes.in/returns", "finding": "FAQ schema: missing",
                                  "suggested_correction": "Add FAQPage markup.", "status": "open"}], "open_total": 3},
    "ai_files": {"published": {"version_no": 2, "published_at": "2026-12-02T10:00"}, "releases": 3, "pending_review": 1, "approved_unpublished": 0,
                 "last_validation": {"status": "warning", "drift": True, "created_at": "2026-12-10T08:00"},
                 "live_files": {"llms.txt": {"status": 200, "managed": True, "url": "https://acmeshoes.in/llms.txt"},
                                "llms-full.txt": {"status": 404, "managed": False, "url": "https://acmeshoes.in/llms-full.txt"}},
                 "deployments": [{"created_at": "2026-12-02T10:00", "action": "deploy", "target": "github", "status": "written"}]},
    "geo_studio": {"content": [{"title": "Best trail shoes for monsoon", "format": "guide", "status": "PUBLISHED", "target_prompt": "best monsoon shoes",
                                "published_url": "https://acmeshoes.in/blog/monsoon"},
                               {"title": "Sizing explained", "format": "faq", "status": "IN_REVIEW", "target_keyword": "shoe sizing"}],
                   "outreach": {"prospects": 4, "contacted": 0, "messages_sent": 0, "response_rate": None, "published": 0, "verified_backlinks": 0,
                                "delivery_not_configured": 2, "delivery_failed": 0},
                   "campaigns": [{"name": "Monsoon roundup", "outreach_type": "resource_page", "status": "open"}], "publishes": []},
    "attribution": {"start": "2026-11-11", "end": "2026-12-11",
                    "crm": {"status": "MEASURED", "notes": [], "rows": [
                        {"kind": "lead", "channel": "ai", "ai_engine": "chatgpt", "converted": 1, "amount": None, "currency": None},
                        {"kind": "lead", "channel": "organic_search", "ai_engine": None, "converted": 0},
                        {"kind": "deal_won", "channel": "ai", "ai_engine": "chatgpt", "amount": 12000.0, "currency": "INR"}]},
                    "analytics": {"status": "NOT_CONNECTED", "reason": "Adobe Analytics is not connected."}},
    "backlinks": {"summary": {"status": "ESTIMATED", "metrics": {"referring_domains": 140, "backlinks": 2300, "domain_rank": 212}},
                  "verified_states": {"live": 3, "missing": 1}, "verified_total": 4,
                  "verified": [{"source_url": "https://blog.example/post", "link_state": "missing", "anchor": "acme", "dofollow": 1, "last_verified": "2026-12-09T00:00"}],
                  "decisions": {"reviewed": 2, "disavow": 1, "keep": 1}},
}


def _snap(mods):
    return {"project_id": "p1", "project_name": "Acme", "window_days": 30, "as_of": "2026-12-11", "modules": mods, "fingerprint": "abc"}


def test_module_pdfs_show_measured_data():
    for m in ("readiness", "ai_files", "geo_studio", "attribution", "backlinks"):
        h = mr.build_html(PROJECT, m, _snap({m: MODULES[m]}), for_pdf=True)
        assert "could not be rendered" not in h and "is not set up" not in h, m
    h = mr.build_html(PROJECT, "readiness", _snap({"readiness": MODULES["readiness"]}), for_pdf=True)
    assert "61.5" in h and "/returns" in h and "Add FAQPage markup." in h and "Not scored" in h and "Not measured" in h  # no rate → not 0%
    h = mr.build_html(PROJECT, "ai_files", _snap({"ai_files": MODULES["ai_files"]}), for_pdf=True)
    assert "v2" in h and "Drift" in h and "HTTP 404" in h and "HTTP 200" in h
    h = mr.build_html(PROJECT, "geo_studio", _snap({"geo_studio": MODULES["geo_studio"]}), for_pdf=True)
    assert "Best trail shoes for monsoon" in h and "/blog/monsoon" in h and "not sent because email delivery is not configured" in h
    assert "Response rate" in h and "Not measured" in h
    h = mr.build_html(PROJECT, "attribution", _snap({"attribution": MODULES["attribution"]}), for_pdf=True)
    assert "INR 12,000" in h and "chatgpt" in h and "<b>Adobe Analytics:</b>" not in h  # not connected → no note, no zeros
    h = mr.build_html(PROJECT, "backlinks", _snap({"backlinks": MODULES["backlinks"]}), for_pdf=True)
    assert "140" in h and "75.0% of the links Dristik checked are live" in h and "blog.example/post" in h and "1 marked disavow" in h


def test_module_pdfs_are_honest_when_not_set_up():
    for m in ("readiness", "ai_files", "geo_studio", "attribution", "backlinks"):
        h = mr.build_html(PROJECT, m, _snap({m: {}}), for_pdf=True)
        assert "is not set up for this project" in h and "could not be rendered" not in h, m
        h = mr.build_html(PROJECT, m, _snap({m: {"_error": "DB locked"}}), for_pdf=True)
        assert "could not be read for this book" in h, m
    # Backlinks with no index data but verified links: index figures are "Not measured", never 0.
    bl = {**MODULES["backlinks"], "summary": {"status": "NOT_CONNECTED", "metrics": None}}
    assert "Not measured" in mr.build_html(PROJECT, "backlinks", _snap({"backlinks": bl}), for_pdf=True)


def test_restricted_attribution_in_shared_book():
    d = SimpleNamespace(raw={"workspace": _snap({"attribution": {"_restricted": ["admin", "owner"]}}), "detail": True}, domain="acmeshoes.in")
    h = ws.attribution_block(d)
    assert "restricted in your organisation" in h and "INR" not in h


def test_audit_book_places_new_sections_in_seo_geo_cro(env):  # noqa: F811
    from app.reports.books.render import render_book_html

    snap = _snap(MODULES)
    complete = render_book_html(REPORT, "COMPLETE", snap)
    geo = complete.split('id="ch-geo"')[1].split('id="ch-aeo"')[0]
    assert "AI readiness of your pages" in geo and "AI files: llms.txt" in geo and "GEO content &amp; citation outreach" in geo
    seo = complete.split('id="ch-seo"')[1].split('id="ch-geo"')[0]
    assert "Backlinks: link index &amp; Dristik-verified links" in seo
    cro = complete.split('id="ch-cro"')[1].split('id="ch-entity"')[0]
    assert "Revenue attribution: AI referrals" in cro and "INR 12,000" in cro
    for chap in (geo, seo, cro):
        nums = [int(n) for n in re.findall(r"<h3>\d+\.(\d+) ", chap)]
        assert nums == sorted(nums) and len(nums) == len(set(nums)), nums
    assert "verified backlinks" in complete and "revenue attribution" in complete  # table of contents
    none = render_book_html(REPORT, "COMPLETE", None)
    assert "Backlinks: link index" not in none and "Revenue attribution: AI referrals" not in none


def test_collectors_and_route_access(env, monkeypatch, tmp_path):  # noqa: F811
    from app.bi import store as bi_store
    from app.main import app
    from app.reports.books.workspace_intel import collect_project

    c = TestClient(app)
    org, pid, *_ = _setup(c)
    monkeypatch.setattr(mr, "_ROOT", tmp_path)
    project = c.get(f"/api/v1/projects/{pid}").json()
    snap = collect_project(org, project, ["readiness", "ai_files", "geo_studio", "attribution", "backlinks"])
    for m in ("readiness", "ai_files", "geo_studio", "attribution", "backlinks"):
        assert snap["modules"][m] == {}, (m, snap["modules"][m])  # nothing set up, no paid call, no error
    # Revenue is hidden from the shared audit book when an organisation restricts it, but not from the module PDF for allowed roles.
    assert collect_project(org, project, None)["modules"]["attribution"] == {"_restricted": sorted(bi_store.DEFAULT_SENSITIVE_ROLES)}
    b = f"/api/v1/projects/{pid}/reports/modules"
    for m in ("readiness", "ai_files", "geo_studio", "attribution", "backlinks"):
        h = c.get(f"{b}/{m}", params={"format": "html"})
        assert h.status_code == 200 and "is not set up for this project" in h.text, m
    monkeypatch.setattr("app.bi.store.role_of", lambda user: "viewer")
    assert c.get(f"{b}/attribution", params={"format": "html"}).status_code == 403
    assert c.get(f"{b}/backlinks", params={"format": "html"}).status_code == 200
    other = TestClient(app)
    other.post("/api/v1/auth/signup", json={"full_name": "Other", "email": f"o_{uuid.uuid4().hex[:8]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"O {uuid.uuid4().hex[:6]}"})
    assert other.get(f"{b}/readiness", params={"format": "html"}).status_code == 404
