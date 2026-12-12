"""Project monitoring rules, alert dedupe, webhook delivery, and audit history compare."""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.workspace import competitive, history, monitoring
from app.workspace import connections


def _answers(acme_cited: bool, rival_named: bool):
    return [
        {"query_text": "best crm", "engine_name": "ChatGPT", "is_live": True, "status": "SUCCESS",
         "raw_response": ("Rival is good. " if rival_named else "") + ("Acme too." if acme_cited else ""),
         "citations": ["https://acme.io/a"] if acme_cited else []},
        {"query_text": "crm pricing", "engine_name": "ChatGPT", "is_live": True, "status": "SUCCESS",
         "raw_response": "Rival pricing." if rival_named else "Many options.", "citations": []},
    ]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    state = {
        "audits": [
            {"analysis_id": "run_new", "status": "completed", "score_overall": 61.0, "score_ai_visibility": 20.0,
             "completed_at": "2026-12-05T00:00:00+00:00", "page_count": 50},
            {"analysis_id": "run_old", "status": "completed", "score_overall": 72.0, "score_ai_visibility": 30.0,
             "completed_at": "2026-11-28T00:00:00+00:00", "page_count": 50},
        ],
        "reports": {
            "run_new": {"geo_benchmark_report": {"evaluations": _answers(False, True)},
                        "findings": [{"rule_id": "R1", "title": "Missing titles", "severity": "high", "category": "seo"},
                                     {"rule_id": "R3", "title": "Slow LCP", "severity": "critical", "category": "perf"}]},
            "run_old": {"geo_benchmark_report": {"evaluations": _answers(True, False)},
                        "findings": [{"rule_id": "R1", "title": "Missing titles", "severity": "high", "category": "seo"},
                                     {"rule_id": "R2", "title": "No sitemap", "severity": "medium", "category": "seo"}]},
        },
    }
    fake_audits = lambda org, hosts, limit=10, **_: state["audits"]  # noqa: E731
    monkeypatch.setattr(competitive, "audits_for_hosts", fake_audits)
    monkeypatch.setattr(history, "audits_for_hosts", fake_audits)
    monkeypatch.setattr(connections, "audits_for_hosts", fake_audits)
    loader = lambda org, aid: state["reports"].get(aid)  # noqa: E731
    monkeypatch.setattr(competitive, "_load_report", loader)
    monkeypatch.setattr(history, "_load_report", loader)
    yield state


def _client():
    from app.main import app

    c = TestClient(app)
    r = c.post("/api/v1/auth/signup", json={"full_name": "Mon Owner", "email": f"mon_{uuid.uuid4().hex[:10]}@example.com",
                                            "password": "OwnerPass1", "organization_name": f"Mon {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c


def _project(c):
    pid = c.post("/api/v1/projects", json={"primary_domain": "acme.io"}).json()["project_id"]
    c.put(f"/api/v1/projects/{pid}/brand", json={"brand_name": "Acme", "aliases": [], "focus_areas": []})
    c.put(f"/api/v1/projects/{pid}/competitors", json={"competitors": [{"domain": "rival.com", "name": "Rival"}]})
    return pid


def test_rules_fire_once_from_stored_observations(env):
    c = _client()
    pid = _project(c)
    out = c.post(f"/api/v1/projects/{pid}/alerts/evaluate").json()
    rules = {a["rule"] for a in out["created"]}
    assert {"site_health_drop", "ai_visibility_drop", "competitor_overtook", "lost_ai_citation"} <= rules
    lost = next(a for a in out["created"] if a["rule"] == "lost_ai_citation")
    assert lost["evidence"]["lost"] == [{"query": "best crm", "engine": "ChatGPT"}]
    checks = {ch["rule"]: ch["status"] for ch in out["checks"]}
    assert checks["search_clicks_drop"] == "NOT_MEASURED"  # no Search Console: never a drop to zero
    assert checks["ai_traffic_drop"] == "NOT_CONFIGURED"
    # Re-evaluation over the same observations adds nothing.
    assert c.post(f"/api/v1/projects/{pid}/alerts/evaluate").json()["created"] == []
    listed = c.get(f"/api/v1/projects/{pid}/alerts").json()["alerts"]
    assert len(listed) == len(out["created"]) and all(a["delivery_status"] == "NOT_CONFIGURED" for a in listed)


def test_single_audit_is_not_measured_and_rules_can_be_disabled(env):
    env["audits"] = env["audits"][:1]
    c = _client()
    pid = _project(c)
    out = c.post(f"/api/v1/projects/{pid}/alerts/evaluate").json()
    assert out["created"] == []
    assert {ch["rule"]: ch["status"] for ch in out["checks"]}["site_health_drop"] == "NOT_MEASURED"

    env["audits"] = [*env["audits"], {"analysis_id": "run_old", "status": "completed", "score_overall": 72.0,
                                       "completed_at": "2026-11-28T00:00:00+00:00", "page_count": 50}]
    off = {r: {"enabled": False} for r in monitoring.DEFAULT_RULES}
    assert c.put(f"/api/v1/projects/{pid}/monitoring", json={"rules": off}).status_code == 200
    assert c.post(f"/api/v1/projects/{pid}/alerts/evaluate").json()["created"] == []
    assert c.put(f"/api/v1/projects/{pid}/monitoring", json={"rules": {"nope": {}}}).status_code == 400


def test_acknowledge_and_tenant_isolation(env):
    c = _client()
    pid = _project(c)
    alert = c.post(f"/api/v1/projects/{pid}/alerts/evaluate").json()["created"][0]
    other = _client()
    assert other.get(f"/api/v1/projects/{pid}/alerts").status_code == 404
    assert other.post(f"/api/v1/projects/{pid}/alerts/{alert['alert_id']}/acknowledge").status_code == 404
    acked = c.post(f"/api/v1/projects/{pid}/alerts/{alert['alert_id']}/acknowledge").json()
    assert acked["acknowledged_at"]
    open_only = c.get(f"/api/v1/projects/{pid}/alerts?include_acknowledged=false").json()["alerts"]
    assert alert["alert_id"] not in {a["alert_id"] for a in open_only}


def test_webhook_is_https_ssrf_guarded_signed_and_secret_shown_once(env, monkeypatch):
    c = _client()
    pid = _project(c)
    assert c.put(f"/api/v1/projects/{pid}/monitoring", json={"webhook_url": "http://hooks.example.com/x"}).status_code == 400
    assert c.put(f"/api/v1/projects/{pid}/monitoring", json={"webhook_url": "https://127.0.0.1/x"}).status_code == 400

    monkeypatch.setattr("app.core.security.ssrf.is_safe_url", lambda url: (True, ""))
    saved = c.put(f"/api/v1/projects/{pid}/monitoring", json={"webhook_url": "https://hooks.example.com/x"}).json()
    secret = saved["webhook_secret"]
    assert secret.startswith("whsec_")
    again = c.get(f"/api/v1/projects/{pid}/monitoring").json()
    assert "webhook_secret" not in again and again["has_webhook_secret"] is True

    sent = []

    def fake_post(url, body, headers):
        sent.append((url, body, headers))
        return 204

    monkeypatch.setattr(monitoring, "_post", fake_post)
    created = c.post(f"/api/v1/projects/{pid}/alerts/evaluate").json()["created"]
    assert len(sent) == len(created) > 0
    url, body, headers = sent[0]
    assert headers["X-Dristik-Signature"] == monitoring.sign(body, secret, headers["X-Dristik-Timestamp"])
    assert all(a["delivery_status"] == "DELIVERED" for a in c.get(f"/api/v1/projects/{pid}/alerts").json()["alerts"])
    assert c.post(f"/api/v1/projects/{pid}/monitoring/test-webhook").json()["status"] == "DELIVERED"


def test_history_compare(env):
    c = _client()
    pid = _project(c)
    body = c.get(f"/api/v1/projects/{pid}/history/compare?baseline=run_old&current=run_new").json()
    overall = next(s for s in body["scores"] if s["key"] == "score_overall")
    assert overall["change"] == -11.0
    assert [f["rule_id"] for f in body["findings"]["new"]] == ["R3"]
    assert [f["rule_id"] for f in body["findings"]["resolved"]] == ["R2"]
    assert body["findings"]["persisting"] == 1
    assert c.get(f"/api/v1/projects/{pid}/history/compare?baseline=run_x&current=run_new").status_code == 404
