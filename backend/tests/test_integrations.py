"""Enterprise integrations: connector lifecycle and statuses, token refresh, rate limits, disconnect and revocation,
tenant isolation, HubSpot / Salesforce / Slack / monday.com behaviour against mocked provider APIs, CRM attribution in
the BI engine, the OAuth 2.0 authorization server (PKCE, code replay, refresh rotation and reuse), API keys and
scopes, the read-only MCP tools and resources, and the BI feeds (REST and OData v4)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import secrets
import uuid
from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from test_bi import API, NOW, seed_project

from app.enterprise_integrations import alerts, attribution, bi_feeds, framework, mcp, store
from app.enterprise_integrations.framework import Status


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_REGISTRY_DB", str(tmp_path / "projects.db"))
    monkeypatch.setenv("CREDENTIAL_ENCRYPTION_KEY", secrets.token_hex(32))
    import app.db.enterprise_intelligence_schema as eis
    from app.core.config import settings

    monkeypatch.setattr(eis, "get_enterprise_db_path", lambda db_path=None: db_path or str(tmp_path / "enterprise.db"))
    monkeypatch.setattr(settings, "CREDENTIAL_ENCRYPTION_KEY", None, raising=False)
    monkeypatch.setattr(settings, "AUTH_SECRET", "t" * 48)
    monkeypatch.setenv("HUBSPOT_CLIENT_ID", "hs_id")
    monkeypatch.setenv("HUBSPOT_CLIENT_SECRET", "hs_secret")
    monkeypatch.setenv("SALESFORCE_CLIENT_ID", "sf_id")
    monkeypatch.setenv("SALESFORCE_CLIENT_SECRET", "sf_secret")
    bi_feeds._CACHE.clear()
    yield tmp_path
    framework.TRANSPORT = None


def run(coro):
    return asyncio.run(coro)


class Mock:
    """Route table for httpx.MockTransport: (METHOD, path-prefix) -> handler or a list of responses consumed in order."""

    def __init__(self):
        self.routes = {}
        self.calls = []

    def on(self, method, path, *responses):
        self.routes[(method, path)] = list(responses)
        return self

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, str(request.url), request.headers.get("authorization"), request.content))
        best = None
        for (m, p), v in self.routes.items():
            if m == request.method and (request.url.host + request.url.path).startswith(p) and (best is None or len(p) > len(best[0])):
                best = (p, v)
        if best is None:
            return httpx.Response(404, json={"message": "no route"})
        queue = best[1]
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if callable(item):
            return item(request)
        status, body = item if isinstance(item, tuple) else (200, item)
        headers = {}
        if isinstance(body, dict) and "_headers" in body:
            headers, body = body["_headers"], {k: v for k, v in body.items() if k != "_headers"}
        return httpx.Response(status, json=body, headers=headers)


def use(mock: Mock) -> Mock:
    framework.TRANSPORT = httpx.MockTransport(mock)
    return mock


USER_A = SimpleNamespace(org_id="org_a", user_id="u_a", email="admin@a.io", role="owner")
USER_B = SimpleNamespace(org_id="org_b", user_id="u_b", email="admin@b.io", role="owner")


def seeded(org, provider, creds, *, project_id=None, settings=None, auth_type="oauth"):
    user = USER_A if org == "org_a" else USER_B
    cid = framework._new_conn(user, framework.provider(provider), project_id, auth_type, settings or {}, Status.CONFIGURED, "CONNECT")
    framework._set(cid, credentials_enc=store.seal(creds), scopes_json=store.j(creds.pop("_scopes", [])))
    return cid


# ------------------------------------------------------------------------------ HubSpot: lifecycle, statuses, sync, attribution
def hubspot_ok(m: Mock, *, deals_status=200) -> Mock:
    return (m.on("GET", "api.hubapi.com/account-info/v3/details", {"portalId": 42, "companyCurrency": "USD", "timeZone": "UTC"})
            .on("GET", "api.hubapi.com/crm/v3/objects/contacts", {"results": []})
            .on("GET", "api.hubapi.com/crm/v3/objects/companies", {"results": []})
            .on("GET", "api.hubapi.com/crm/v3/objects/deals", (deals_status, {"message": "missing scopes"} if deals_status != 200 else {"results": []}))
            .on("GET", "api.hubapi.com/crm/v3/pipelines/deals", {"results": [{"id": "default", "label": "Sales", "stages": [
                {"id": "won", "label": "Closed won", "displayOrder": 5, "metadata": {"isClosed": "true", "probability": "1.0"}}]}]}))


def test_credentials_alone_never_make_a_connector_operational(env):
    p = seed_project("org_a")
    # wrong format is rejected before anything is stored
    with pytest.raises(framework.Invalid):
        run(framework.connect_credentials(USER_A, "hubspot", project_id=p["project_id"], fields={"access_token": "not-a-token"}, settings={}))
    # token accepted by format, but the provider rejects it -> FAILED, not OPERATIONAL
    use(Mock().on("GET", "api.hubapi.com/account-info", (401, {"message": "expired"})))
    c = run(framework.connect_credentials(USER_A, "hubspot", project_id=p["project_id"], fields={"access_token": "pat-na1-bad"}, settings={}))
    assert c["status"] == "FAILED" and c["status"] != "OPERATIONAL"
    # token works but a required permission is missing -> FAILED with the failing check recorded
    use(hubspot_ok(Mock(), deals_status=403))
    c = run(framework.connect_credentials(USER_A, "hubspot", project_id=p["project_id"], fields={"access_token": "pat-na1-ok"}, settings={}))
    assert c["status"] == "FAILED" and any(ch["check"] == "read deals" and not ch["passed"] for ch in c["checks"])
    # everything verifies -> OPERATIONAL, account and pipelines discovered, a first sync scheduled
    use(hubspot_ok(Mock()))
    c = run(framework.verify("org_a", c["connection_id"]))
    assert c["status"] == "OPERATIONAL" and c["account"]["id"] in (42, "42") and c["next_sync_at"]
    stored = store.one("SELECT credentials_enc FROM ig_connections WHERE connection_id=?", (c["connection_id"],))
    assert "pat-na1-ok" not in stored["credentials_enc"]  # encrypted at rest
    # provider unreachable -> UNMEASURED (unknown), not FAILED and not OPERATIONAL
    use(Mock().on("GET", "api.hubapi.com/account-info", (503, {}), (503, {}), (503, {})))
    assert run(framework.verify("org_a", c["connection_id"]))["status"] == "UNMEASURED"
    # tenant isolation
    with pytest.raises(KeyError):
        framework.get("org_b", c["connection_id"])
    assert framework.list_connections("org_b") == []


def test_hubspot_sync_feeds_crm_attribution_and_the_bi_engine(env):
    from app.bi import engine

    p = seed_project("org_a")
    cid = seeded("org_a", "hubspot", {"access_token": "pat-1"}, project_id=p["project_id"], auth_type="credentials")
    m = use(hubspot_ok(Mock()))
    run(framework.verify("org_a", cid))
    day = "2026-12-01T10:00:00.000Z"
    contacts = {"results": [
        {"id": "c1", "properties": {"email": "Jane@Buyer.com", "createdate": day, "lastmodifieddate": day, "lifecyclestage": "customer",
                                    "hs_analytics_first_url": "https://acmecrm.io/pricing?utm_campaign=q4", "hs_analytics_first_referrer": "https://chatgpt.com/",
                                    "hs_analytics_source": "AI_REFERRALS", "hs_lifecyclestage_lead_date": day}},
        {"id": "c2", "properties": {"email": "bob@else.org", "createdate": day, "lastmodifieddate": day, "hs_analytics_source": "ORGANIC_SEARCH",
                                    "hs_analytics_first_url": "https://acmecrm.io/blog/x"}}]}
    deals = {"results": [{"id": "d1", "properties": {"dealname": "Big", "amount": "1200", "dealstage": "won", "hs_is_closed_won": "true",
                                                     "hs_is_closed": "true", "closedate": "2026-12-03T00:00:00Z", "createdate": day,
                                                     "hs_lastmodifieddate": day}}]}
    m.on("POST", "api.hubapi.com/crm/v3/objects/contacts/search", contacts)
    m.on("POST", "api.hubapi.com/crm/v3/objects/companies/search", {"results": []})
    m.on("POST", "api.hubapi.com/crm/v3/objects/deals/search", deals)
    m.on("POST", "api.hubapi.com/crm/v4/associations/deals/contacts/batch/read", {"results": [{"from": {"id": "d1"}, "to": [{"toObjectId": "c1"}]}]})
    res = run(framework.sync("org_a", cid, trigger="manual", actor="admin@a.io", full=True))
    assert res["status"] == "succeeded" and res["records_stored"] >= 4
    contact = framework.records("org_a", "crm_contact")[0]
    assert "email" not in contact and contact["email_domain"] == "buyer.com" and len(contact["email_sha256"]) == 64  # pseudonymised
    rows = attribution.crm_rows("org_a", p["project_id"], "2026-11-01T00:00:00+00:00", "2026-12-31T00:00:00+00:00")
    assert rows["status"] == "MEASURED"
    won = [r for r in rows["rows"] if r["kind"] == "deal_won"][0]
    assert won["amount"] == 1200 and won["channel"] == "ai" and won["ai_engine"] and won["page"].endswith("/pricing")
    plan = {"metrics": ["crm_revenue", "crm_leads"], "dimensions": ["channel"], "date_range": {"preset": "custom", "start": "2026-11-01", "end": "2026-12-30"}}
    out = engine.execute("org_a", p, plan, user=SimpleNamespace(user_id="u", email="e", role="owner", org_id="org_a"), with_references=False)
    by = {r["channel"]: r for r in out["rows"]}
    assert by["ai"]["crm_revenue"] == 1200 and by["ai"]["crm_leads"] == 1 and by["organic_search"]["crm_leads"] == 1
    # another organisation sees nothing
    assert attribution.crm_rows("org_b", p["project_id"], "2026-11-01", "2026-12-31")["status"] == "NOT_CONNECTED"
    # second sync is incremental: the search window starts at the cursor
    run(framework.sync("org_a", cid))
    body = json.loads([c for c in m.calls if c[1].endswith("/contacts/search")][-1][3])
    assert int(body["filterGroups"][0]["filters"][0]["value"]) > 0


# ------------------------------------------------------------------------------ token refresh, rate limits, retries, disconnect
def test_refresh_on_401_rate_limit_backoff_and_disconnect_revokes(env):
    p = seed_project("org_a")
    cid = seeded("org_a", "hubspot", {"access_token": "old", "refresh_token": "r1"}, project_id=p["project_id"])
    m = use(Mock())
    m.on("GET", "api.hubapi.com/account-info", lambda r: httpx.Response(200, json={"portalId": 1}) if r.headers["authorization"] == "Bearer new"
         else httpx.Response(401, json={"message": "expired"}))
    m.on("POST", "api.hubapi.com/oauth/v1/token", {"access_token": "new", "refresh_token": "r2", "expires_in": 1800})
    ctx = framework.Ctx(framework.provider("hubspot"), framework.get("org_a", cid))
    assert run(ctx.request("GET", "https://api.hubapi.com/account-info/v3/details"))["portalId"] == 1
    creds = store.unseal(framework.get("org_a", cid)["credentials_enc"])
    assert creds["access_token"] == "new" and creds["refresh_token"] == "r2"  # rotated refresh token persisted
    assert any(e["action"] == "oauth.refreshed" for e in store.select("SELECT action FROM ig_events WHERE org_id='org_a'"))
    # hosts outside the provider allow-list are refused (SSRF guard)
    with pytest.raises(framework.ProviderError):
        run(ctx.request("GET", "https://169.254.169.254/latest/meta-data"))
    # 429 with Retry-After is retried, then surfaces as a rate-limit error with the delay
    m.on("GET", "api.hubapi.com/crm/v3/objects/contacts", (429, {"_headers": {"Retry-After": "7"}}))
    with pytest.raises(framework.ProviderError) as e:
        run(ctx.request("GET", "https://api.hubapi.com/crm/v3/objects/contacts"))
    assert e.value.kind == "rate_limit" and e.value.retry_after == 7
    # a failed sync records the run, schedules a retry and degrades after repeated failures
    framework._set(cid, status=Status.OPERATIONAL.value)
    m.on("POST", "api.hubapi.com/crm/v3/objects/contacts/search", (500, {}))
    for _ in range(3):
        framework._set(cid, next_sync_at=None)
        r = run(framework.sync("org_a", cid))
        assert r["status"] == "failed"
    c = framework.get("org_a", cid)
    assert c["status"] == "DEGRADED" and c["consecutive_failures"] == 3 and c["next_sync_at"]
    # disconnect revokes at the provider, wipes credentials, and the connection can no longer sync
    m.on("DELETE", "api.hubapi.com/oauth/v1/refresh-tokens", (204, {}))
    run(framework.disconnect("org_a", cid, actor="admin@a.io"))
    c = framework.get("org_a", cid)
    assert c["status"] == "DISCONNECTED" and not c.get("credentials_enc") and any(x[0] == "DELETE" for x in m.calls)
    with pytest.raises(framework.Invalid):
        run(framework.sync("org_a", cid))


# ------------------------------------------------------------------------------ Salesforce: per-operation verification
def test_salesforce_verifies_each_operation_individually(env):
    inst = "https://acme.my.salesforce.com"
    cid = seeded("org_a", "salesforce", {"access_token": "a", "refresh_token": "r", "instance_url": inst, "_hosts": ["acme.my.salesforce.com"]})

    def describe(obj, ok=True):
        from app.enterprise_integrations.providers.salesforce import OBJECTS

        return (200, {"queryable": True, "fields": [{"name": f} for f in OBJECTS[obj][0]]}) if ok else (403, [{"errorCode": "INSUFFICIENT_ACCESS"}])

    m = use(Mock())
    m.on("GET", "acme.my.salesforce.com/services/oauth2/userinfo", {"organization_id": "00D1", "name": "Ann", "preferred_username": "ann@acme"})
    m.on("GET", "acme.my.salesforce.com/services/data/", [{"version": "59.0"}, {"version": "60.0"}])
    for obj in ("Account", "Contact", "Opportunity", "OpportunityStage"):
        m.on("GET", f"acme.my.salesforce.com/services/data/v60.0/sobjects/{obj}/describe", describe(obj))
    m.on("GET", "acme.my.salesforce.com/services/data/v60.0/sobjects/Lead/describe", describe("Lead", ok=False))
    m.on("GET", "acme.my.salesforce.com/services/data/v60.0/sobjects/Campaign/describe", describe("Campaign"))
    m.on("GET", "acme.my.salesforce.com/services/data/v60.0/query", {"done": True, "records": [
        {"MasterLabel": "Closed Won", "ApiName": "Closed Won", "IsClosed": True, "IsWon": True, "SortOrder": 9}]})
    c = run(framework.verify("org_a", cid))
    ops = c["discovery"]["operations"]
    assert c["status"] == "DEGRADED"  # an optional object (Lead) is not readable
    assert ops["account_mapping"]["verified"] and ops["opportunity_sync"]["verified"] and ops["revenue_association"]["verified"]
    assert not ops["lead_attribution"]["verified"] and not ops["landing_page_attribution"]["verified"]
    # a non-Salesforce instance URL is refused
    bad = seeded("org_a", "salesforce", {"access_token": "a", "instance_url": "https://evil.example.com"})
    assert run(framework.verify("org_a", bad))["status"] == "FAILED"


# ------------------------------------------------------------------------------ Slack alerts and monday.com tasks
def test_slack_alerts_dedupe_deliver_and_record_failures(env):
    p = seed_project("org_a")
    cid = seeded("org_a", "slack", {"access_token": "xoxb-1", "_scopes": ["chat:write", "channels:read", "team:read"]})
    m = use(Mock())
    m.on("POST", "slack.com/api/auth.test", {"ok": True, "team_id": "T1", "team": "Acme", "user_id": "U1"})
    m.on("GET", "slack.com/api/auth.test", {"ok": True, "team_id": "T1", "team": "Acme", "user_id": "U1"})
    m.on("GET", "slack.com/api/conversations.list", {"ok": True, "channels": [{"id": "C1", "name": "seo-alerts", "is_private": False}],
                                                     "response_metadata": {"next_cursor": ""}})
    c = run(framework.verify("org_a", cid))
    assert c["status"] in ("OPERATIONAL", "DEGRADED"), c["status_reason"]
    with pytest.raises(framework.Invalid):  # channel not visible to the app
        alerts.subscribe(USER_A, project_id=p["project_id"], connection_id=cid, channel_id="C999", events=["workflow_failed"], thresholds={})
    with pytest.raises(KeyError):  # another org cannot even see this connection
        alerts.subscribe(USER_B, project_id=p["project_id"], connection_id=cid, channel_id="C1", events=["workflow_failed"], thresholds={})
    alerts.subscribe(USER_A, project_id=p["project_id"], connection_id=cid, channel_id="C1",
                     events=["ai_visibility_dropped", "factcheck_contradiction"], thresholds={"visibility_drop_pts": 15})
    assert alerts.fire("org_a", p["project_id"], "factcheck_contradiction", "r1", "Contradiction", {"summary": "AI says price is $5"})
    assert alerts.fire("org_a", p["project_id"], "factcheck_contradiction", "r1", "Contradiction", {}) is None  # deduped
    alerts.fire("org_a", p["project_id"], "ai_visibility_dropped", "w1", "Drop", {"drop_pts": 12, "answers": 50})  # below the 15-pt threshold
    posted = []
    m.on("POST", "slack.com/api/chat.postMessage", lambda r: posted.append(json.loads(r.content)) or httpx.Response(200, json={"ok": True, "ts": "1.2"}))
    assert run(alerts.deliver_pending("org_a")) == {"sent": 1, "failed": 0}
    assert posted[0]["channel"] == "C1" and "AI says price is $5" in posted[0]["text"]
    assert store.one("SELECT status, external_id FROM ig_deliveries WHERE org_id='org_a'") == {"status": "delivered", "external_id": "1.2"}
    # the app was removed from the channel: permanent failure, recorded, not retried and not reported as sent
    alerts.fire("org_a", p["project_id"], "factcheck_contradiction", "r2", "Contradiction 2", {})
    m.on("POST", "slack.com/api/chat.postMessage", {"ok": False, "error": "not_in_channel"})
    assert run(alerts.deliver_pending("org_a")) == {"sent": 0, "failed": 1}
    d = store.one("SELECT status, error FROM ig_deliveries WHERE org_id='org_a' AND status!='delivered'")
    assert d["status"] == "failed" and "not_in_channel" in d["error"]


def test_monday_task_from_finding_is_created_once_and_updated(env):
    p = seed_project("org_a")
    cid = seeded("org_a", "monday", {"access_token": "tok", "_scopes": ["boards:read", "boards:write", "me:read", "users:read"]})
    sent = []

    def gql(r):
        q = json.loads(r.content)
        sent.append(q)
        if "me {" in q["query"]:
            return httpx.Response(200, json={"data": {"me": {"id": 1, "name": "Ann", "account": {"id": 9, "name": "Acme", "slug": "acme"}}}})
        if "boards(" in q["query"]:
            return httpx.Response(200, json={"data": {"boards": [{"id": 77, "name": "SEO", "board_kind": "public", "groups": [{"id": "topics", "title": "To do"}],
                                                                  "columns": [{"id": "status", "title": "Status", "type": "status"},
                                                                              {"id": "person", "title": "Owner", "type": "people"},
                                                                              {"id": "date4", "title": "Due", "type": "date"}]}]}})
        if "users(" in q["query"]:
            return httpx.Response(200, json={"data": {"users": [{"id": 5, "name": "Bo", "enabled": True}]}})
        if "create_item" in q["query"]:
            return httpx.Response(200, json={"data": {"create_item": {"id": "9001"}}})
        if "change_multiple_column_values" in q["query"]:
            return httpx.Response(200, json={"data": {"change_multiple_column_values": {"id": "9001"}}})
        return httpx.Response(200, json={"errors": [{"message": "unexpected"}]})

    use(Mock().on("POST", "api.monday.com/v2", gql))
    assert run(framework.verify("org_a", cid))["status"] == "OPERATIONAL"
    args = dict(connection_id=cid, project_id=p["project_id"], board_id="77", group_id="topics", title="Fix contradiction about pricing",
                description="AI says $5", source_kind="factcheck", source_id="r1", status="Working on it", assignee_id="5", due_date="2026-12-20")
    t = run(alerts.create_task(USER_A, **args))
    assert t["created"] and t["item_id"] == "9001"
    cv = json.loads(sent[-1]["variables"]["cv"]) if isinstance(sent[-1]["variables"]["cv"], str) else sent[-1]["variables"]["cv"]
    assert cv["status"] == {"label": "Working on it"} and cv["date4"] == {"date": "2026-12-20"} and cv["person"]["personsAndTeams"][0]["id"] == 5
    again = run(alerts.create_task(USER_A, **args))
    assert not again["created"] and again["link_id"] == t["link_id"]  # one item per finding
    with pytest.raises(framework.Invalid):
        run(alerts.create_task(USER_A, **{**args, "source_id": "r2", "assignee_id": "999"}))  # not a member of the account
    with pytest.raises(KeyError):
        run(alerts.update_task(USER_B, t["link_id"], status="Done"))  # other organisation
    u = run(alerts.update_task(USER_A, t["link_id"], status="Done"))
    assert u["status"] == "Done"


# ------------------------------------------------------------------------------ OAuth authorization server, MCP and BI feeds over HTTP
def _signup(name="IG"):
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    r = c.post(f"{API}/auth/signup", json={"full_name": "Owner", "email": f"ig_{uuid.uuid4().hex[:10]}@example.com", "password": "OwnerPass1",
                                          "organization_name": f"{name} {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    me = c.get(f"{API}/auth/me").json()["user"]
    return c, me.get("org_id") or me["organization"]["org_id"]


def _pkce():
    v = secrets.token_urlsafe(48)
    return v, base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).decode().rstrip("=")


def _rpc(c, token, method, params=None):
    return c.post(f"{API}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                  headers={"Authorization": f"Bearer {token}"})


def test_oauth_pkce_flow_mcp_tools_and_token_lifecycle(env):
    c, org = _signup()
    p = seed_project(org)
    other = seed_project(org, domain="other.io")
    # discovery metadata at the origin root
    meta = c.get("/.well-known/oauth-authorization-server").json()
    assert meta["code_challenge_methods_supported"] == ["S256"] and meta["token_endpoint"].endswith("/oauth2/token")
    assert c.get("/.well-known/oauth-protected-resource").json()["resource"].endswith("/mcp")
    # unauthenticated MCP calls point clients at the metadata
    r = c.__class__(c.app).post(f"{API}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401 and "resource_metadata=" in r.headers["www-authenticate"]
    # dynamic registration: public client, https or localhost redirect only
    assert c.post(f"{API}/oauth2/register", json={"redirect_uris": ["http://evil.com/cb"]}).status_code == 400
    cl = c.post(f"{API}/oauth2/register", json={"client_name": "Claude", "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"]}).json()
    verifier, challenge = _pkce()
    params = {"client_id": cl["client_id"], "redirect_uri": "https://claude.ai/api/mcp/auth_callback", "response_type": "code", "scope": "mcp:read",
              "state": "xyz", "code_challenge": challenge, "code_challenge_method": "S256"}
    a = c.get(f"{API}/oauth2/authorize", params=params, follow_redirects=False)
    assert a.status_code == 302 and "/oauth/consent?" in a.headers["location"]
    assert c.get(f"{API}/oauth2/authorize", params={**params, "redirect_uri": "https://claude.ai/other"}, follow_redirects=False).status_code == 400
    assert c.get(f"{API}/oauth2/authorize", params={k: v for k, v in params.items() if k != "code_challenge"}, follow_redirects=False).status_code == 400
    d = c.get(f"{API}/oauth2/consent", params=params).json()
    assert d["client"]["name"] == "Claude" and d["scopes"][0]["scope"] == "mcp:read"
    # a tampered consent (different redirect) is refused
    assert c.post(f"{API}/oauth2/consent", json={"params": {**params, "state": "other"}, "consent_token": d["consent_token"], "approve": True}).status_code == 400
    dec = c.post(f"{API}/oauth2/consent", json={"params": params, "consent_token": d["consent_token"], "approve": True,
                                                "project_ids": [p["project_id"]]}).json()
    q = parse_qs(urlparse(dec["redirect_to"]).query)
    assert q["state"] == ["xyz"] and dec["redirect_to"].startswith("https://claude.ai/api/mcp/auth_callback?")
    form = {"grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": params["redirect_uri"], "client_id": cl["client_id"]}
    assert c.post(f"{API}/oauth2/token", data={**form, "code_verifier": "x" * 50}).json()["error"] == "invalid_grant"  # wrong verifier
    tok = c.post(f"{API}/oauth2/token", data={**form, "code_verifier": verifier}).json()
    assert tok["access_token"].startswith("dat_") and tok["expires_in"] == 3600
    access = tok["access_token"]
    # MCP: the token exposes only the read-only tools; the org comes from the token
    tools = _rpc(c, access, "tools/list").json()["result"]["tools"]
    assert sorted(t["name"] for t in tools) == sorted(mcp.TOOLS) and len(tools) == 13 and all(t["annotations"]["readOnlyHint"] for t in tools)
    env_ = _rpc(c, access, "tools/call", {"name": "get_ai_visibility", "arguments": {"project_id": p["project_id"], "days": 60}}).json()["result"]
    s = env_["structuredContent"]
    assert set(s) >= {"status", "data", "date_range", "freshness", "coverage", "sources", "limitations", "error"}
    assert s["status"] in ("OK", "PARTIAL") and s["data"]["totals"]["ai_visibility_pct"] is not None
    # project outside the grant, another org's ID, unknown args and write tools are all refused
    assert _rpc(c, access, "tools/call", {"name": "get_ai_visibility", "arguments": {"project_id": other["project_id"]}}).json()["result"][
        "structuredContent"]["error"]["code"] == "forbidden"
    assert _rpc(c, access, "tools/call", {"name": "get_ai_visibility", "arguments": {"project_id": p["project_id"], "org_id": "org_a"}}).json()[
        "result"]["structuredContent"]["error"]["code"] == "invalid_argument"
    assert _rpc(c, access, "tools/call", {"name": "dristik_audit_start", "arguments": {"website_url": "https://x.io"}}).json()["error"]["code"] == -32601
    # unmeasured sources report their real status, with no data
    conv = _rpc(c, access, "tools/call", {"name": "get_workflow_status", "arguments": {"project_id": p["project_id"]}}).json()["result"]["structuredContent"]
    assert conv["status"] in ("NOT_MEASURED", "NOT_CONNECTED") and not (conv["data"] or {}).get("runs")
    res = _rpc(c, access, "resources/list").json()["result"]["resources"]
    assert any(x["uri"].endswith(f"{p['project_id']}/brand-profile") for x in res) and not any(other["project_id"] in x["uri"] for x in res)
    rd = _rpc(c, access, "resources/read", {"uri": f"dristik://projects/{p['project_id']}/ai-visibility-report"}).json()["result"]
    assert json.loads(rd["contents"][0]["text"])["status"] in ("OK", "PARTIAL")
    assert store.select("SELECT 1 FROM ig_events WHERE org_id=? AND category='mcp' AND action='tool.call'", (org,))  # audited
    # code replay revokes what the code issued
    assert c.post(f"{API}/oauth2/token", data={**form, "code_verifier": verifier}).json()["error"] == "invalid_grant"
    assert _rpc(c, access, "tools/list").status_code == 401
    # a fresh grant: refresh rotation, reuse detection kills the family
    d = c.get(f"{API}/oauth2/consent", params=params).json()
    code = parse_qs(urlparse(c.post(f"{API}/oauth2/consent", json={"params": params, "consent_token": d["consent_token"], "approve": True}).json()[
        "redirect_to"]).query)["code"][0]
    t1 = c.post(f"{API}/oauth2/token", data={**form, "code": code, "code_verifier": verifier}).json()
    t2 = c.post(f"{API}/oauth2/token", data={"grant_type": "refresh_token", "refresh_token": t1["refresh_token"], "client_id": cl["client_id"]}).json()
    assert t2["access_token"] != t1["access_token"] and _rpc(c, t2["access_token"], "ping").status_code == 200
    reuse = c.post(f"{API}/oauth2/token", data={"grant_type": "refresh_token", "refresh_token": t1["refresh_token"], "client_id": cl["client_id"]})
    assert reuse.json()["error"] == "invalid_grant" and _rpc(c, t2["access_token"], "ping").status_code == 401
    # admins see and revoke connected clients
    t3 = c.post(f"{API}/oauth2/token", data={**form, "code": parse_qs(urlparse(c.post(f"{API}/oauth2/consent", json={
        "params": params, "consent_token": c.get(f"{API}/oauth2/consent", params=params).json()["consent_token"], "approve": True}).json()[
        "redirect_to"]).query)["code"][0], "code_verifier": verifier}).json()
    live = [x for x in c.get(f"{API}/integrations-center/connected-clients").json()["clients"] if x["active"]]
    assert len(live) == 1
    assert c.delete(f"{API}/integrations-center/connected-clients/{live[0]['family_id']}").status_code == 200
    assert _rpc(c, t3["access_token"], "ping").status_code == 401
    # RFC 7009 revocation by the client
    d = c.get(f"{API}/oauth2/consent", params=params).json()
    code = parse_qs(urlparse(c.post(f"{API}/oauth2/consent", json={"params": params, "consent_token": d["consent_token"], "approve": True}).json()[
        "redirect_to"]).query)["code"][0]
    t4 = c.post(f"{API}/oauth2/token", data={**form, "code": code, "code_verifier": verifier}).json()
    assert c.post(f"{API}/oauth2/revoke", data={"token": t4["refresh_token"], "client_id": cl["client_id"]}).status_code == 200
    assert _rpc(c, t4["access_token"], "ping").status_code == 401
    # denial returns access_denied to the client
    d = c.get(f"{API}/oauth2/consent", params=params).json()
    deny = c.post(f"{API}/oauth2/consent", json={"params": params, "consent_token": d["consent_token"], "approve": False}).json()
    assert "error=access_denied" in deny["redirect_to"] and "state=xyz" in deny["redirect_to"]


def test_api_keys_scopes_rate_limits_and_bi_feeds(env):
    from fastapi.testclient import TestClient

    from app.main import app

    c, org = _signup()
    p = seed_project(org)
    c2, org2 = _signup("Other")
    p2 = seed_project(org2, domain="beta-two.io")
    k = c.post(f"{API}/integrations-center/api-keys", json={"name": "Power BI", "scopes": ["bi:read"], "project_ids": [p["project_id"]],
                                                            "rate_per_minute": 100}).json()
    key = k["token"] if "token" in k else k["api_key"]
    assert key.startswith("dak_")
    assert all("token_hash" not in x for x in c.get(f"{API}/integrations-center/api-keys").json()["keys"])
    anon = TestClient(app)
    h = {"Authorization": f"Bearer {key}"}
    assert anon.get(f"{API}/bi-feeds/v1/whoami", headers=h).json()["project_ids"] == [p["project_id"]]
    ds = {d["key"] for d in anon.get(f"{API}/bi-feeds/v1/datasets", headers=h).json()["datasets"]}
    assert {"ai_visibility", "citations", "competitors", "organic_search", "backlinks", "ai_traffic", "conversions", "revenue"} <= ds
    sch = anon.get(f"{API}/bi-feeds/v1/datasets/ai_visibility/schema", headers=h).json()
    assert sch["schema_version"] == "v1" and sch["date_column"] == "date" and len(sch["fingerprint"]) == 16
    url = f"{API}/bi-feeds/v1/projects/{p['project_id']}/datasets/ai_visibility/rows"
    first = anon.get(url, params={"page_size": 1}, headers=h)
    body = first.json()
    assert first.status_code == 200 and body["total_rows"] > 1 and len(body["rows"]) == 1 and body["next_page_token"]
    second = anon.get(url, params={"page_size": 1, "page_token": body["next_page_token"]}, headers=h).json()
    assert second["rows"][0]["row_id"] != body["rows"][0]["row_id"]
    assert anon.get(url, params={"page_size": 1}, headers={**h, "If-None-Match": first.headers["etag"]}).status_code == 304
    # Basic auth (Power BI / Tableau): any user name, key as password
    basic = {"Authorization": "Basic " + base64.b64encode(f"powerbi:{key}".encode()).decode()}
    odata = f"{API}/bi-feeds/v1/odata/{p['project_id']}"
    assert "AiVisibility" in anon.get(odata + "/$metadata", headers=basic).text
    o = anon.get(odata + "/AiVisibility", params={"$top": "2", "$count": "true", "$filter": f"date ge {(NOW - timedelta(days=60)).date()} and date lt {(NOW + timedelta(days=1)).date()}"}, headers=basic).json()
    assert len(o["value"]) == 2 and o["@odata.count"] > 2 and "@odata.nextLink" not in o  # $top satisfied
    o = anon.get(odata + "/AiVisibility", params={"$select": "date,ai_engine"}, headers=basic).json()
    assert set(o["value"][0]) == {"date", "ai_engine", "row_id"}
    assert anon.get(odata + "/AiVisibility", params={"$filter": "date ge 2020-01-01 or 1 eq 1"}, headers=basic).status_code == 400
    assert anon.get(odata + "/AiVisibility", params={"$expand": "x"}, headers=basic).status_code == 400
    assert anon.get(odata + "/AiVisibility", params={"$filter": "date ge 2020-01-01 and date lt 2099-01-01"}, headers=basic).json()["error"][
        "code"] == "RangeTooLarge"
    # tenant and grant boundaries
    assert anon.get(f"{API}/bi-feeds/v1/projects/{p2['project_id']}/datasets/ai_visibility/rows", headers=h).status_code == 403
    k_all = c.post(f"{API}/integrations-center/api-keys", json={"name": "all", "scopes": ["bi:read"]}).json()
    k_all = k_all.get("token") or k_all.get("api_key")
    assert anon.get(f"{API}/bi-feeds/v1/projects/{p2['project_id']}/datasets/ai_visibility/rows",
                    headers={"Authorization": f"Bearer {k_all}"}).status_code == 404  # other org's project is not found, not leaked
    mk = c.post(f"{API}/integrations-center/api-keys", json={"name": "Claude", "scopes": ["mcp:read"]}).json()
    mk = mk.get("token") or mk.get("api_key")
    assert anon.get(url, headers={"Authorization": f"Bearer {mk}"}).status_code == 403  # wrong scope
    assert _rpc(anon, key, "tools/list").status_code == 403  # bi key cannot use MCP
    assert _rpc(anon, mk, "tools/list").status_code == 200
    # members cannot manage keys; another org cannot revoke this org's key
    assert c2.delete(f"{API}/integrations-center/api-keys/{k['token_id']}").status_code == 404
    # rate limit: the eleventh request in a minute on a 10/minute key is refused with Retry-After
    slow = c.post(f"{API}/integrations-center/api-keys", json={"name": "slow", "scopes": ["bi:read"], "rate_per_minute": 10}).json()
    sh = {"Authorization": f"Bearer {slow.get('token') or slow.get('api_key')}"}
    codes = [anon.get(f"{API}/bi-feeds/v1/whoami", headers=sh) for _ in range(11)]
    assert [r.status_code for r in codes[:10]] == [200] * 10 and codes[10].status_code == 429 and codes[10].headers["retry-after"]
    # revocation is immediate, and every export is logged
    assert c.delete(f"{API}/integrations-center/api-keys/{k['token_id']}").status_code == 200
    assert anon.get(f"{API}/bi-feeds/v1/whoami", headers=h).status_code == 401
    log = c.get(f"{API}/integrations-center/export-log").json()["exports"]
    assert any(x["protocol"] == "odata" for x in log) and any(x["protocol"] == "rest" and x["rows"] == 1 for x in log)
    sec = c.get(f"{API}/integrations-center/security-log").json()["events"]
    assert any(e["action"] == "api_key.revoked" for e in sec) or any("revoked" in e["action"] for e in sec)
    # the Looker Studio connector source is served with this deployment's URL filled in
    gs = c.get(f"{API}/integrations-center/bi/looker-connector/Code.gs").text
    assert "__DRISTIK_API_BASE__" not in gs and "/bi-feeds/v1" in gs
    ov = c.get(f"{API}/integrations-center/overview").json()
    assert {x["key"] for x in ov["providers"]} == {"adobe_analytics", "hubspot", "salesforce", "slack", "monday"} and ov["credentials_encryption"]["ready"]


def test_odata_filter_parser_is_strict():
    with pytest.raises(bi_feeds.FeedError):
        bi_feeds.parse_filter("date ge 2026-01-01; DROP TABLE x", "ai_visibility")
    with pytest.raises(bi_feeds.FeedError):
        bi_feeds.parse_filter("nope eq 1", "ai_visibility")
    conds = bi_feeds.parse_filter("date ge 2026-01-01 and date lt 2026-02-01 and ai_engine eq 'O''Brien'", "ai_visibility")
    assert conds[2] == ("ai_engine", "eq", "O'Brien")
    assert bi_feeds.range_from_filter(conds, "ai_visibility") == ("2026-01-01", "2026-02-01")
    assert bi_feeds.range_from_filter(bi_feeds.parse_filter("date le 2026-01-31", "ai_visibility"), "ai_visibility") == (None, "2026-02-01")
