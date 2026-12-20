"""Closes the Phase 7 gaps: GA4 events/segments/revenue, GTM inspection, test authorisations
(sandbox submission, login), video capture and CAS-backed artifacts."""
import asyncio
import functools
import http.server
import json
import os
import threading
from datetime import datetime, timedelta, timezone

import pytest

from app.connectors.google.google_api import parse_ga4_conversion_reports
from app.connectors.google.google_report import _analytics_from_payload
from app.cro.conversion_intelligence import build_funnel, revenue_attribution
from app.cro.gtm_inspector import container_ids, measurement_coverage, parse_container
from app.cro.lab_store import AuthorizationError, LabStore, validate_request

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "cro_site")


def _report(dims, mets, rows):
    return {"dimensionHeaders": [{"name": d} for d in dims], "metricHeaders": [{"name": m} for m in mets],
            "rows": [{"dimensionValues": [{"value": v} for v in r[0]], "metricValues": [{"value": str(v)} for v in r[1]]} for r in rows]}


BATCH = {"_key_metric": "keyEvents", "reports": [
    _report(["eventName"], ["eventCount"], [(["page_view"], [9000]), (["form_start"], [400]), (["generate_lead"], [120]), (["cta_click"], [1500]), (["purchase"], [10])]),
    _report(["deviceCategory"], ["sessions", "keyEvents", "totalRevenue"], [(["desktop"], [6000, 90, 4000]), (["mobile"], [4000, 30, 1000])]),
    _report(["sessionDefaultChannelGroup"], ["sessions", "keyEvents", "totalRevenue"], [(["Organic Search"], [7000, 100, 4500])]),
    _report(["landingPagePlusQueryString"], ["sessions", "keyEvents", "totalRevenue", "bounceRate"], [(["/pricing"], [2000, 60, 3000, 0.4]), (["/"], [5000, 40, 2000, 0.5])]),
    _report([], ["totalRevenue", "purchaseRevenue", "transactions", "keyEvents"], [([], [5000, 5000, 10, 120])]),
]}


# --- GA4 --------------------------------------------------------------------------------

def test_ga4_batch_parses_events_segments_and_revenue():
    conv = parse_ga4_conversion_reports(BATCH)
    assert conv["events"]["form_start"] == 400 and conv["events"]["generate_lead"] == 120
    assert conv["devices"][0] == {"segment": "desktop", "sessions": 6000, "key_events": 90, "revenue": 4000.0}
    assert conv["revenue"]["transactions"] == 10
    base = {"metricHeaders": [{"name": "sessions"}, {"name": "conversions"}], "rows": [{"metricValues": [{"value": "10000"}, {"value": "120"}]}]}
    channel = _analytics_from_payload("123", base, conversion=conv)
    funnel = build_funnel(channel)
    assert [s["value"] for s in funnel["stages"]] == [10000, 1500, 400, 120]
    assert funnel["form_abandonment_pct"] == 70.0 and funnel["cta_click_through_pct"] == 15.0
    assert funnel["revenue"] == 5000
    assert funnel["segments"]["devices"][0]["conversion_rate_pct"] == 1.5
    ra = funnel["revenue_attribution"]
    assert ra["status"] == "MEASURED" and ra["by_landing_page"][0]["segment"] == "/pricing" and ra["by_landing_page"][0]["share_pct"] == 60.0


def test_revenue_not_reported_when_not_tracked():
    assert revenue_attribution({"state": "MEASURED", "sessions": 10, "revenue": {"total_revenue": 0, "transactions": 0}})["status"] == "NOT_TRACKED"
    assert revenue_attribution({"state": "NOT_CONNECTED"})["status"] == "NOT_CONNECTED"
    assert build_funnel({"state": "MEASURED", "sessions": 10, "revenue": {"total_revenue": 0, "transactions": 0}})["revenue"] is None


# --- GTM --------------------------------------------------------------------------------

GTM_JS = """(function(){var data = {"resource": {"version": "12", "macros": [{"function": "__c", "vtp_value": "G-TEST12345"}],
 "tags": [{"function": "__googtag", "vtp_tagId": ["macro", 0]}, {"function": "__ga4e", "vtp_eventName": "generate_lead"},
          {"function": "__ga4e", "vtp_eventName": "cta_click"}, {"function": "__awct"}, {"function": "__lcl"}, {"function": "__html"}],
 "predicates": [], "rules": []}, "runtime": []};})();"""


def test_gtm_container_is_parsed_without_executing_it():
    c = parse_container(GTM_JS, "GTM-ABCD12")
    assert c["status"] == "INSPECTED" and c["ga4_measurement_ids"] == ["G-TEST12345"]
    assert c["ga4_events"] == ["cta_click", "generate_lead"] and c["lead_events"] == ["generate_lead"]
    assert c["listeners"] == ["link_click"] and c["ads_conversion_tags"] == 1
    assert container_ids('<script>gtm("GTM-ABCD12")</script> G-XYZ98765') == {"gtm": ["GTM-ABCD12"], "ga4": ["G-XYZ98765"]}
    assert parse_container("var x = 1;", "GTM-ZZZZ")["status"] == "UNPARSEABLE"


def test_measurement_gaps_compare_tags_with_conversion_actions():
    none = measurement_coverage([{"container_id": "GTM-A", "status": "INSPECTED", "listeners": [], "lead_events": [], "ga4_measurement_ids": ["G-1"]}],
                                [], lead_forms=2, cta_actions=5)
    assert len(none["gaps"]) == 2
    ok = measurement_coverage([parse_container(GTM_JS, "GTM-ABCD12")], [], lead_forms=2, cta_actions=5)
    assert ok["gaps"] == []


# --- authorisations ------------------------------------------------------------------------

def _req(**kw):
    base = {"attest_test_environment": True, "journeys": ["lead_forms"], "sandbox_endpoints": ["https://acme.test/api/test/"]}
    base.update(kw)
    return base


def test_authorization_validation():
    with pytest.raises(AuthorizationError):
        validate_request("acme.test", _req(attest_test_environment=False))
    with pytest.raises(AuthorizationError):
        validate_request("acme.test", _req(sandbox_endpoints=["https://evil.example/api/"]))
    with pytest.raises(AuthorizationError):
        validate_request("acme.test", _req(sandbox_endpoints=["http://acme.test/api/"]))
    with pytest.raises(AuthorizationError):
        validate_request("acme.test", _req(journeys=["login"], login={"login_url": "https://acme.test/login"}))
    with pytest.raises(AuthorizationError):
        validate_request("acme.test", _req(valid_days=90))
    v = validate_request("acme.test", _req(sandbox_endpoints=["https://api.stripe.com/v1/test/"], third_party_endpoints_confirmed=True,
                                           journeys=["checkout"]))
    assert v["journeys"] == ["checkout"]


def test_store_encrypts_credentials_and_scopes_by_org(tmp_path, monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "EXTERNAL_INTEGRATION_ENCRYPTION_KEY", "unit-test-key-material", raising=False)
    # The SSRF guard fails closed on DNS errors; the reserved .test domain never resolves, so give it a public IP.
    import app.core.security.ssrf as ssrf
    monkeypatch.setattr(ssrf, "_resolve_hostname_ips", lambda host: ("93.184.216.34",))
    store = LabStore(str(tmp_path / "lab.db"))
    login = {"login_url": "https://acme.test/login", "username_selector": "#u", "password_selector": "#p",
             "submit_selector": "#go", "username": "qa@acme.test", "password": "s3cret!"}
    rec = store.create("org1", "user1", "https://www.acme.test", _req(journeys=["lead_forms", "login"], login=login,
                                                                      post_login_urls=["https://acme.test/account"]))
    assert rec["status"] == "ACTIVE" and rec["login"]["credentials"] == "stored encrypted"
    assert "s3cret" not in json.dumps(store.list("org1"))
    if os.path.exists(str(tmp_path / "lab.db")):  # SQLite file; on PostgreSQL the row check below covers it
        raw = open(str(tmp_path / "lab.db"), "rb").read()
        assert b"s3cret" not in raw
    with store._c() as c:
        stored = json.dumps([list(r) for r in c.execute("SELECT * FROM test_authorizations").fetchall()], default=str)
    assert "s3cret" not in stored
    active = store.active_for("org1", "acme.test")
    assert active["login"]["password"] == "s3cret!"
    assert store.active_for("org2", "acme.test") is None
    assert store.revoke("org1", rec["authorization_id"], "user1") and store.active_for("org1", "acme.test") is None
    # artifacts are served only to their organisation
    store.record_artifact("org1", "run1", "video", "cas://abc/abc.webm", "abc", "https://acme.test/")
    assert store.artifact("org1", "abc") and store.artifact("org2", "abc") is None


# --- live: sandbox submission, failure, login, video ---------------------------------------

def _serve(status_for_lead=200):
    received = []

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            received.append((self.path, self.rfile.read(n).decode()))
            if self.path == "/api/login":
                self.send_response(302)
                self.send_header("Set-Cookie", "session=ok; Path=/")
                self.send_header("Location", "/account.html")
            else:
                self.send_response(status_for_lead)
            self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=FIXTURE))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, received


def _browser_run(coro_fn):
    from playwright.async_api import async_playwright

    async def go():
        async with async_playwright() as p:
            try:
                b = await p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium not available: {exc}")
            try:
                return await coro_fn(b)
            finally:
                await b.close()
    return asyncio.run(go())


def test_authorised_sandbox_submission_is_verified_and_recorded_on_video(tmp_path):
    from app.cro.conversion_lab import run_lab
    srv, received = _serve(200)
    base = f"http://127.0.0.1:{srv.server_port}"
    auth = {"authorization_id": "cta_test", "journeys": ["lead_forms"], "sandbox_endpoints": [f"{base}/api/"],
            "test_values": {"name": "QA Bot", "email": "qa@acme.test"}}
    lab = _browser_run(lambda b: run_lab(b, f"{base}/index.html", viewports=("desktop",), authorization=auth,
                                         artifact_dir=str(tmp_path), record_video=True))
    srv.shutdown()
    forms = {f.form_id: f for f in lab.forms}
    assert forms["contact"].submits == "VERIFIED"
    posts = [r for r in received if r[0] == "/api/lead"]
    assert posts and "qa%40acme.test" in posts[-1][1]  # the authorised test values were used
    assert lab.authorization_id == "cta_test"
    assert lab.videos and os.path.exists(lab.videos[0]["path"])


def test_authorised_submission_error_is_reported(tmp_path):
    from app.cro.conversion_lab import run_lab
    srv, _ = _serve(500)
    base = f"http://127.0.0.1:{srv.server_port}"
    auth = {"journeys": ["lead_forms"], "sandbox_endpoints": [f"{base}/api/"]}
    lab = _browser_run(lambda b: run_lab(b, f"{base}/index.html", viewports=("desktop",), authorization=auth))
    srv.shutdown()
    assert {f.form_id: f for f in lab.forms}["contact"].submits == "SUBMISSION_FAILED"


def test_unlisted_endpoint_stays_blocked_even_with_authorisation():
    from app.cro.conversion_lab import run_lab
    srv, received = _serve(200)
    base = f"http://127.0.0.1:{srv.server_port}"
    auth = {"journeys": ["lead_forms"], "sandbox_endpoints": [f"{base}/sandbox-only/"]}
    lab = _browser_run(lambda b: run_lab(b, f"{base}/index.html", viewports=("desktop",), authorization=auth))
    srv.shutdown()
    assert [r for r in received if r[0] == "/api/lead"] == []
    assert {f.form_id: f for f in lab.forms}["contact"].submits == "REQUEST_BLOCKED_BY_AUDIT"


def test_login_journey_produces_logged_in_session():
    from app.cro.conversion_lab import login_state, run_lab
    srv, received = _serve(200)
    base = f"http://127.0.0.1:{srv.server_port}"
    auth = {"journeys": ["login"], "sandbox_endpoints": [f"{base}/api/login"],
            "login": {"login_url": f"{base}/login.html", "username_selector": "#u", "password_selector": "#p",
                      "submit_selector": "#go", "username": "qa@acme.test", "password": "pw"}}

    async def flow(b):
        state, detail = await login_state(b, auth)
        assert state is not None, detail
        return state, await run_lab(b, f"{base}/account.html", viewports=("desktop",), storage_state=state, authorization=auth)

    state, lab = _browser_run(flow)
    srv.shutdown()
    assert any(c["name"] == "session" for c in state["cookies"])
    assert lab.auth_context == "logged_in"
    assert any(r[0] == "/api/login" for r in received)


def test_artifacts_move_to_cas(tmp_path, monkeypatch):
    from app.cro import lab_store
    from app.cro.conversion_lab import LabEvidence, PageLabResult, persist_artifacts
    from app.db import storage_cas

    monkeypatch.setattr(lab_store, "_store", LabStore(str(tmp_path / "lab.db")))
    monkeypatch.setattr(storage_cas, "get_cas_storage", lambda: storage_cas.ContentAddressableStorage(str(tmp_path / "cas")))
    png = tmp_path / "shot.png"
    png.write_bytes(b"\x89PNG fake")
    lab = PageLabResult(url="https://acme.test/", evidence=[LabEvidence(check="x", viewport="desktop", url="u", detail="d", screenshot_path=str(png))])
    assert persist_artifacts(lab, "org1", "run1") == 1
    h = lab.evidence[0].artifact_hash
    assert lab_store.get_lab_store().artifact("org1", h)["kind"] == "screenshot"
