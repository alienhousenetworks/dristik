"""Agency pitch workspaces: agency mode and caps, pitch creation and validation, the route guard, quota-checked
analyses, white-label reports with expiring read-only links and PDF, seven-day expiry, retention purge, conversion,
and tenant isolation."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agency_pitch import engines, report, service, store

API = "/api/v1"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setenv("PITCH_COST_PER_AI_ANSWER_USD", "0.05")
    monkeypatch.setenv("PITCH_COST_PER_AUDIT_PAGE_USD", "0.01")
    state = {"jobs": [], "audits": {}, "prompt_calls": 0}
    monkeypatch.setattr(engines, "configured_ids", lambda org=None: {"chatgpt", "gemini"})
    monkeypatch.setattr(engines, "known_engines", lambda org=None: [{"id": e, "name": e.title(), "configured": e != "claude"}
                                                                    for e in ("chatgpt", "gemini", "claude")])
    monkeypatch.setattr(service, "SPAWN", lambda coro: state["jobs"].append(coro))

    from app.workspace import prompts as pr
    from app.workspace.store import get_registry

    async def fake_test(org, project, text, *, prompt_id=None, engine_ids=None):
        state["prompt_calls"] += 1
        results = []
        with sqlite3.connect(get_registry().db_path) as c:
            for e in engine_ids:
                mentioned = int(e == "chatgpt" and "best" in text)
                comps = [{"name": "Rival", "hostname": "rival.com"}]
                c.execute("INSERT INTO project_prompt_runs (run_id, org_id, project_id, prompt_id, prompt_text, engine_id, engine_name, testing_mode, "
                          "is_live, raw_content, brand_mentioned, brand_cited, cited_urls_json, competitors_mentioned_json, latency_ms, error, observed_at) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (uuid.uuid4().hex, org, project["project_id"], prompt_id, text, e, e.title(), "live", 1, "Long answer text about Rival.",
                           mentioned, 0, json.dumps(["https://g2.com/crm"]), json.dumps(comps), 10.0, None, store.now()))
                results.append({"engine_id": e, "is_live": True, "brand_mentioned": bool(mentioned), "brand_cited": False, "error": None})
        return {"status": "ok", "results": results}

    monkeypatch.setattr(pr, "run_prompt_test", fake_test)

    import app.api.routes.audits.analyses as an

    async def fake_start(req, bt, user, model_provider_id=None):
        aid = f"an_{uuid.uuid4().hex[:8]}"
        state["audits"][aid] = {"req": req, "status": "running"}
        return SimpleNamespace(analysis_id=aid)

    monkeypatch.setattr(an, "start_analysis", fake_start)

    import app.workspace.connections as conn

    def fake_audits(org, hosts, limit=20):
        return [{"analysis_id": aid, "status": a["status"], "page_count": 18, "score_overall": 71, "score_human": 66, "score_google": 74,
                 "score_ai_readiness": 58, "score_ai_visibility": None, "score_band": "fair", "completed_at": store.now()}
                for aid, a in state["audits"].items()]

    monkeypatch.setattr(conn, "audits_for_hosts", fake_audits)

    async def fake_pdf(markup):
        state["pdf_markup"] = markup
        return b"%PDF-1.4 test"

    monkeypatch.setattr(report, "RENDER", fake_pdf)
    return state


def _drain(state):
    while state["jobs"]:
        asyncio.run(state["jobs"].pop(0))


def _org(name="Agency"):
    from app.main import app

    c = TestClient(app)
    r = c.post(f"{API}/auth/signup", json={"full_name": "Owner", "email": f"ap_{uuid.uuid4().hex[:10]}@example.com", "password": "OwnerPass1",
                                          "organization_name": f"{name} {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    me = c.get(f"{API}/auth/me").json()["user"]
    return c, me.get("org_id") or me["organization"]["org_id"]


PITCH = {"prospect_name": "Northwind CRM", "website": "northwind-crm.io", "contact_email": "cmo@northwind-crm.io",
         "capabilities": ["ai_visibility", "competitor_visibility", "content_opportunities", "seo_audit", "website_intelligence"],
         "engines": ["chatgpt", "gemini"], "prompts": ["best crm for small teams", "crm with email sync"], "competitors": ["rival.com"],
         "quotas": {"max_prompts": 5, "max_engines": 2, "max_pages": 20, "crawl_budget": 40, "max_reports": 2, "max_ai_answers": 100}}


def _agency(c):
    assert c.put(f"{API}/agency/mode", json={"mode": "AGENCY"}).status_code == 200
    r = c.put(f"{API}/agency/branding", json={"branding": {"agency_name": "Bright Agency", "primary_color": "#123456", "contact_email": "hi@bright.example",
                                                           "logo_url": "https://bright.example/logo.png"}})
    assert r.status_code == 200, r.text


def test_agency_mode_caps_and_creation_validation(env):
    c, org = _org()
    r = c.post(f"{API}/agency/pitches", json=PITCH)
    assert r.status_code == 422 and "agency mode" in r.json()["detail"]["message"]
    _agency(c)
    assert c.put(f"{API}/agency/caps", json={"caps": {"max_pages": 5000}}).status_code == 422
    assert c.put(f"{API}/agency/branding", json={"branding": {"primary_color": "red"}}).status_code == 422
    assert c.put(f"{API}/agency/branding", json={"branding": {"logo_url": "http://insecure.example/x.png"}}).status_code == 422
    over = {**PITCH, "quotas": {**PITCH["quotas"], "max_pages": 999}}
    assert "agency limit" in c.post(f"{API}/agency/pitches", json=over).json()["detail"]["message"]
    nodep = {**PITCH, "capabilities": ["competitor_visibility"]}
    assert "needs AI Visibility" in c.post(f"{API}/agency/pitches", json=nodep).json()["detail"]["message"]
    bad_engine = {**PITCH, "engines": ["chatgpt", "skynet"]}
    assert "Unknown AI engine" in c.post(f"{API}/agency/pitches", json=bad_engine).json()["detail"]["message"]
    too_many = {**PITCH, "prompts": [f"prompt number {i}" for i in range(6)]}
    assert "exceed the limit" in c.post(f"{API}/agency/pitches", json=too_many).json()["detail"]["message"]

    r = c.post(f"{API}/agency/pitches", json=PITCH)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["status"] == "ACTIVE" and p["quotas"]["max_pages"] == 20
    exp = datetime.fromisoformat(p["expires_at"]) - datetime.fromisoformat(p["created_at"])
    assert timedelta(days=6, hours=23) < exp <= timedelta(days=7, seconds=5)
    proj = c.get(f"{API}/projects/{p['project_id']}").json()
    assert proj["workspace_mode"] == "PITCH"
    listed = c.get(f"{API}/projects").json()["projects"]
    assert next(x for x in listed if x["project_id"] == p["project_id"])["workspace_mode"] == "PITCH"
    # leaving agency mode is blocked while a pitch is active
    assert c.put(f"{API}/agency/mode", json={"mode": "STANDARD"}).status_code == 422
    ov = c.get(f"{API}/agency/overview").json()
    assert ov["active"] == 1 and ov["branding"]["agency_name"] == "Bright Agency" and len(ov["catalog"]["capabilities"]) == 8


def test_guard_restricts_pitch_project_routes(env):
    c, _ = _org()
    _agency(c)
    p = c.post(f"{API}/agency/pitches", json=PITCH).json()
    base = f"{API}/projects/{p['project_id']}"
    assert c.get(base + "/brand").status_code != 403  # always readable
    r = c.get(base + "/readiness/grades")  # AI readiness not permitted in this pitch
    assert r.status_code == 403 and r.json()["code"] == "PITCH_WORKSPACE_RESTRICTED"
    assert c.post(base + "/prompts", json={"prompt_text": "sneaky extra prompt"}).status_code == 403  # writes go via the pitch API
    assert c.put(base + "/competitors", json={"competitors": []}).status_code == 403
    from app.agency_pitch.guard import decide

    assert decide("GET", f"/api/v1/projects/{p['project_id']}/seo/x") is None
    assert decide("GET", f"/api/projects/{p['project_id']}/pr/prospects")[0] == 403
    assert decide("DELETE", f"/api/v1/projects/{p['project_id']}")[0] == 403
    assert decide("GET", "/api/v1/projects/proj_not_a_pitch/pr") is None


def test_analyses_quotas_usage_and_report_sharing(env):
    c, org = _org()
    _agency(c)
    p = c.post(f"{API}/agency/pitches", json=PITCH).json()
    pid = p["pitch_id"]
    assert c.post(f"{API}/agency/pitches/{pid}/jobs", json={"kind": "ai_readiness"}).status_code == 422  # not permitted
    r = c.post(f"{API}/agency/pitches/{pid}/jobs", json={"kind": "ai_visibility"})
    assert r.status_code == 200, r.text
    assert r.json()["est_cost_usd"] == pytest.approx(4 * 0.05)
    assert c.post(f"{API}/agency/pitches/{pid}/jobs", json={"kind": "ai_visibility"}).status_code == 422  # already running
    _drain(env)
    d = c.get(f"{API}/agency/pitches/{pid}").json()
    job = d["jobs"][0]
    assert job["status"] == "succeeded" and job["result"]["answers"] == 4 and job["result"]["mentioned"] == 1
    assert d["usage"]["used"]["ai_answers"] == 4 and d["usage"]["used"]["cost_usd"] == pytest.approx(0.2)

    # audit: page budget and crawl budget enforced, usage settled from the real page count
    assert "per-analysis limit" in c.post(f"{API}/agency/pitches/{pid}/jobs", json={"kind": "audit", "pages": 25}).json()["detail"]["message"]
    r = c.post(f"{API}/agency/pitches/{pid}/jobs", json={"kind": "audit", "pages": 20})
    assert r.status_code == 200, r.text
    _drain(env)
    aid = next(iter(env["audits"]))
    assert env["audits"][aid]["req"].max_crawl_pages == 20 and env["audits"][aid]["req"].audit_tier == "basic"
    assert c.get(f"{API}/agency/pitches/{pid}").json()["usage"]["used"]["crawl_budget"] == 20  # reserved while running
    env["audits"][aid]["status"] = "completed"
    from app.agency_pitch import runner

    assert runner.settle_audits() == 1
    d = c.get(f"{API}/agency/pitches/{pid}").json()
    assert d["usage"]["used"]["crawl_budget"] == 18 and aid in d["analysis_ids"]
    # crawl budget: 18 used of 40, so another 20-page audit (38) fits but a second would not
    c.post(f"{API}/agency/pitches/{pid}/jobs", json={"kind": "audit", "pages": 20})
    _drain(env)
    for k in env["audits"]:
        env["audits"][k]["status"] = "completed"
    runner.settle_audits()
    assert "crawl budget" in c.post(f"{API}/agency/pitches/{pid}/jobs", json={"kind": "audit", "pages": 20}).json()["detail"]["message"].lower()

    # report preview distinguishes measured / derived / unavailable
    prev = c.get(f"{API}/agency/pitches/{pid}/report-preview").json()
    cls = {s["key"]: s["evidence_class"] for s in prev["sections"]}
    assert cls["ai_visibility"] == "MEASURED" and cls["competitor_visibility"] == "MEASURED"
    assert cls["content_opportunities"] == "DERIVED" and cls["website_intelligence"] == "MEASURED"
    assert "NOT_MEASURED" in prev["legend"]

    r = c.post(f"{API}/agency/pitches/{pid}/reports", json={"title": "AI visibility pitch for Northwind", "expires_days": 30,
                                                            "branding": {"accent_color": "#FF0000"}})
    assert r.status_code == 200, r.text
    rep = r.json()
    token = rep["token"]
    assert rep["expires_at"] <= p["expires_at"]  # never outlives the pitch
    from app.main import app

    anon = TestClient(app)
    pub = anon.get(f"{API}/public/pitch-reports/{token}")
    assert pub.status_code == 200, pub.text
    body = pub.json()
    assert body["branding"]["agency_name"] == "Bright Agency" and body["branding"]["accent_color"] == "#FF0000"
    raw = json.dumps(body)
    assert org not in raw and p["project_id"] not in raw and pid not in raw  # no tenant identifiers leak
    assert anon.get(f"{API}/public/pitch-reports/{token}/html").text.count("Measured") >= 1
    pdf = anon.get(f"{API}/public/pitch-reports/{token}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and "Bright Agency" in env["pdf_markup"]
    assert anon.get(f"{API}/public/pitch-reports/not-a-token").status_code == 404
    assert c.get(f"{API}/agency/pitches/{pid}/reports/{rep['report_id']}").json()["views"] == 2

    # report quota (2)
    assert c.post(f"{API}/agency/pitches/{pid}/reports", json={"title": "Second"}).status_code == 200
    assert "report limit" in c.post(f"{API}/agency/pitches/{pid}/reports", json={"title": "Third"}).json()["detail"]["message"]
    # revoke, then rotate gives a new working link and kills the old one
    assert c.post(f"{API}/agency/pitches/{pid}/reports/{rep['report_id']}/revoke").status_code == 200
    assert anon.get(f"{API}/public/pitch-reports/{token}").status_code == 410
    new = c.post(f"{API}/agency/pitches/{pid}/reports/{rep['report_id']}/rotate").json()["token"]
    assert anon.get(f"{API}/public/pitch-reports/{new}").status_code == 200
    assert anon.get(f"{API}/public/pitch-reports/{token}").status_code == 404  # old token no longer exists


def test_ai_answer_quota_blocks_reruns(env):
    c, _ = _org()
    _agency(c)
    p = c.post(f"{API}/agency/pitches", json={**PITCH, "quotas": {**PITCH["quotas"], "max_ai_answers": 10}}).json()
    c.put(f"{API}/agency/pitches/{p['pitch_id']}/prompts", json={"prompts": [f"best crm option {i}" for i in range(5)]})
    r = c.post(f"{API}/agency/pitches/{p['pitch_id']}/jobs", json={"kind": "ai_visibility"})  # 5 x 2 = 10 answers OK
    assert r.status_code == 200
    _drain(env)
    r = c.post(f"{API}/agency/pitches/{p['pitch_id']}/jobs", json={"kind": "ai_visibility"})
    assert r.status_code == 422 and "0 of 10 AI answers left" in r.json()["detail"]["message"]
    ev = c.get(f"{API}/agency/pitches/{p['pitch_id']}").json()["events"]
    assert any(e["action"] == "quota.blocked" for e in ev)


def test_expiry_purge_and_conversion(env):
    c, org = _org()
    _agency(c)
    p = c.post(f"{API}/agency/pitches", json=PITCH).json()
    pid, proj = p["pitch_id"], p["project_id"]
    c.post(f"{API}/agency/pitches/{pid}/jobs", json={"kind": "ai_visibility"})
    _drain(env)
    token = c.post(f"{API}/agency/pitches/{pid}/reports", json={"title": "Pitch"}).json()["token"]
    store.update("ap_pitches", "pitch_id", pid, {"expires_at": store.now(datetime.now(timezone.utc) - timedelta(minutes=1))})
    out = asyncio.run(service.tick())
    assert out["expired"] == 1
    d = c.get(f"{API}/agency/pitches/{pid}").json()
    assert d["status"] == "EXPIRED" and d["purge_after"] and any(e["action"] == "pitch.expired" for e in d["events"])
    from app.main import app

    assert TestClient(app).get(f"{API}/public/pitch-reports/{token}").status_code == 410  # share links revoked
    assert c.get(f"{API}/projects/{proj}/brand").status_code == 410  # workspace closed
    from app.workspace.store import get_registry

    with sqlite3.connect(get_registry().db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM project_prompt_runs WHERE project_id=? AND raw_content!=''", (proj,)).fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM project_prompt_runs WHERE project_id=?", (proj,)).fetchone()[0] == 4  # measurements kept
    assert c.post(f"{API}/agency/pitches/{pid}/jobs", json={"kind": "ai_visibility"}).status_code == 422
    assert c.post(f"{API}/agency/pitches/{pid}/reports", json={"title": "x"}).status_code == 422

    # conversion from EXPIRED keeps the authorised history and reopens the workspace
    r = c.post(f"{API}/agency/pitches/{pid}/convert", json={"plan": "Growth retainer", "deal_value": 4500, "currency": "usd"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "CONVERTED" and d["conversion"]["kept"]["ai_answers"] == 4 and d["conversion"]["kept"]["reports"] == 1
    assert c.get(f"{API}/projects/{proj}").json()["workspace_mode"] == "STANDARD"
    assert c.get(f"{API}/projects/{proj}/readiness/grades").status_code != 403  # no longer restricted
    assert c.post(f"{API}/agency/pitches/{pid}/convert", json={}).status_code == 422
    conv = c.get(f"{API}/agency/conversions").json()
    assert conv["converted"] == 1 and conv["deal_value"] == {"USD": 4500.0} and conv["conversion_rate"] == 100.0

    # a second pitch that expires and passes retention is purged
    p2 = c.post(f"{API}/agency/pitches", json={**PITCH, "website": "other-prospect.io"}).json()
    c.post(f"{API}/agency/pitches/{p2['pitch_id']}/jobs", json={"kind": "ai_visibility"})
    _drain(env)
    c.post(f"{API}/agency/pitches/{p2['pitch_id']}/expire")
    store.update("ap_pitches", "pitch_id", p2["pitch_id"], {"purge_after": store.now(datetime.now(timezone.utc) - timedelta(minutes=1))})
    assert asyncio.run(service.tick())["purged"] == 1
    d2 = c.get(f"{API}/agency/pitches/{p2['pitch_id']}").json()
    assert d2["status"] == "PURGED" and any(e["action"] == "pitch.purged" for e in d2["events"])
    with sqlite3.connect(get_registry().db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM project_prompt_runs WHERE project_id=?", (p2["project_id"],)).fetchone()[0] == 0
    assert "purged" in c.post(f"{API}/agency/pitches/{p2['pitch_id']}/convert", json={}).json()["detail"]["message"]
    assert c.get(f"{API}/agency/pitches/{p2['pitch_id']}").json()["usage"]["used"]["ai_answers"] == 4  # usage history kept


def test_tenant_isolation(env):
    a, _ = _org("Agency A")
    _agency(a)
    p = a.post(f"{API}/agency/pitches", json=PITCH).json()
    rep = a.post(f"{API}/agency/pitches/{p['pitch_id']}/reports", json={"title": "Pitch"}).json()
    b, _ = _org("Agency B")
    _agency(b)
    pid = p["pitch_id"]
    assert b.get(f"{API}/agency/pitches/{pid}").status_code == 404
    assert b.post(f"{API}/agency/pitches/{pid}/jobs", json={"kind": "ai_visibility"}).status_code == 404
    assert b.post(f"{API}/agency/pitches/{pid}/reports", json={"title": "steal"}).status_code == 404
    assert b.get(f"{API}/agency/pitches/{pid}/reports/{rep['report_id']}").status_code == 404
    assert b.post(f"{API}/agency/pitches/{pid}/reports/{rep['report_id']}/revoke").status_code in (404, 422)
    assert b.post(f"{API}/agency/pitches/{pid}/convert", json={}).status_code == 404
    assert b.get(f"{API}/agency/pitches").json() == []
    assert b.get(f"{API}/agency/conversions").json()["pitches"] == 0
    assert b.get(f"{API}/projects/{p['project_id']}").status_code in (403, 404)
    # same prospect pitched by two agencies stays separate
    assert b.post(f"{API}/agency/pitches", json=PITCH).status_code == 200


def test_pitches_and_caps_saved_with_the_old_dollar_limit_still_work(env):
    from app.agency_pitch import policy

    old = {**policy.DEFAULT_CAPS, "max_cost_usd": 0.01}
    old.pop("max_ai_answers")
    c, org = _org()
    _agency(c)
    p = c.post(f"{API}/agency/pitches", json=PITCH).json()
    store.update("ap_agencies", "org_id", org, {"caps_json": json.dumps(old)})
    store.update("ap_pitches", "pitch_id", p["pitch_id"], {"quotas_json": json.dumps({k: v for k, v in old.items() if k in (*policy.QUOTA_KEYS, "max_cost_usd")})})
    assert "max_cost_usd" not in policy.agency(org)["caps"] and policy.validate_caps(policy.agency(org)["caps"])["max_ai_answers"] == 750
    assert c.post(f"{API}/agency/pitches/{p['pitch_id']}/jobs", json={"kind": "ai_visibility"}).status_code == 200
