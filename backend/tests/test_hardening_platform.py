"""Regression tests for the SaaS hardening pass: identity, money, tenancy and outbound requests."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import socket
import sqlite3
import threading
import time
import types
import uuid

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.identity import mfa, service
from app.identity.store import IdentityStore, get_store

PASSWORD = "OwnerPass1"


def _client() -> TestClient:
    from app.main import app

    return TestClient(app)


def _signup(name: str = "Hardening Owner"):
    c = _client()
    email = f"hard_{uuid.uuid4().hex[:10]}@example.com"
    r = c.post("/api/v1/auth/signup", json={"full_name": name, "email": email, "password": PASSWORD,
                                            "organization_name": f"Hard {uuid.uuid4().hex[:6]}"})
    assert r.status_code == 200, r.text
    return c, r.json()["user"]


def _member(owner: TestClient, role: str):
    email = f"mem_{uuid.uuid4().hex[:10]}@example.com"
    r = owner.post("/api/v1/orgs/me/members", json={"full_name": "Team Member", "email": email,
                                                    "password": PASSWORD, "role": role})
    assert r.status_code == 200, r.text
    c = _client()
    assert c.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
    return c, r.json()["user"]


def _in_parallel(*jobs):
    barrier, results = threading.Barrier(len(jobs)), [None] * len(jobs)

    def run(i, job):
        barrier.wait()
        results[i] = job()

    threads = [threading.Thread(target=run, args=(i, j)) for i, j in enumerate(jobs)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    return results


# ---------------------------------------------------------------- credits (two stores = two API servers)
@pytest.fixture()
def two_servers(tmp_path):
    path = str(tmp_path / "identity.db")
    a, b = IdentityStore(path), IdentityStore(path)
    org = a.create_organization("Acme", f"acme-{uuid.uuid4().hex[:6]}")["org_id"]
    yield a, b, org
    a.close()
    b.close()


def test_debits_on_two_servers_never_spend_the_same_credits(two_servers):
    a, b, org = two_servers
    start = a.get_credit_balance(org)

    def spend(store):
        return lambda: sum(store.debit_credits(org, 1, reference_id=uuid.uuid4().hex, audit_tier="t", pages_count=1)[0]
                           for _ in range(start))

    assert sum(_in_parallel(spend(a), spend(b))) == start
    assert a.get_credit_balance(org) == 0
    assert len(a.list_credit_ledger(org, 200)) == start + 1


def test_one_payment_is_credited_once_across_servers(two_servers):
    a, b, org = two_servers
    start = a.get_credit_balance(org)
    real, paused = a._conn, threading.Event()

    class SlowServer:
        """Server A pauses right after checking the ledger, which is when server B gets the same payment."""

        def __getattr__(self, name):
            return getattr(real, name)

        def execute(self, sql, params=()):
            cur = real.execute(sql, params)
            if "FROM credit_ledger" in sql:
                paused.set()
                time.sleep(0.5)
            return cur

    a._conn = SlowServer()
    pay = lambda s: s.add_credits(org, 10, entry_type="PURCHASE", reference_id="pay_1")  # noqa: E731
    first = threading.Thread(target=pay, args=(a,))
    first.start()
    assert paused.wait(5)
    pay(b)
    first.join()
    a._conn = real
    assert a.get_credit_balance(org) == start + 10
    assert [e["entry_type"] for e in a.list_credit_ledger(org)].count("PURCHASE") == 1


def test_failed_write_releases_the_database(two_servers):
    a, b, org = two_servers
    a.create_user(org, "x@example.com", "First", PASSWORD, service.UserRole.VIEWER)
    with pytest.raises(sqlite3.IntegrityError):
        a.create_user(org, "x@example.com", "Second", PASSWORD, service.UserRole.VIEWER)
    assert a._conn.in_transaction is False
    b.touch_login("nobody")  # would wait for the lock and fail


def test_webhook_is_retried_when_granting_credits_failed(monkeypatch):
    from app.api.routes.platform import payments
    from app.payments.store import OrderRecord, payment_store

    _, user = _signup()
    pack = payments.CREDIT_PACKS[0]
    monkeypatch.setattr(settings, "RAZORPAY_WEBHOOK_SECRET", "whsec")
    order_id = f"order_{uuid.uuid4().hex[:8]}"
    payment_store.save_order(OrderRecord(
        order_id=order_id, plan_id=pack["id"], plan_name=pack["name"], amount_inr=int(pack["price_inr"]),
        amount_paise=int(pack["price_inr"]) * 100, target_url="https://example.com", org_id=user["org_id"]))
    body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": f"pay_{order_id}", "order_id": order_id, "amount": int(pack["price_inr"]) * 100}}}}).encode()
    headers = {"x-razorpay-signature": hmac.new(b"whsec", body, hashlib.sha256).hexdigest(),
               "x-razorpay-event-id": f"evt_{order_id}"}
    before = get_store().get_credit_balance(user["org_id"])

    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")

    from app.main import app

    c = TestClient(app, raise_server_exceptions=False)
    with monkeypatch.context() as m:
        m.setattr(get_store(), "add_credits", locked)
        assert c.post("/api/v1/payments/webhooks/razorpay", content=body, headers=headers).status_code == 500
    assert c.post("/api/v1/payments/webhooks/razorpay", content=body, headers=headers).json()["credits_added"] == pack["credits"]
    assert c.post("/api/v1/payments/webhooks/razorpay", content=body, headers=headers).json()["duplicate"] is True
    assert get_store().get_credit_balance(user["org_id"]) == before + pack["credits"]


def test_abandoned_checkouts_do_not_hide_the_paid_plan():
    from app.domain.commercial import plan_limits
    from app.payments.store import OrderRecord, payment_store

    _, user = _signup()

    def order(status):
        payment_store.save_order(OrderRecord(order_id=f"o_{uuid.uuid4().hex}", plan_id="monitoring-growth", plan_name="x",
                                             amount_inr=1, amount_paise=100, target_url="https://e.com",
                                             org_id=user["org_id"], status=status))

    order("paid")
    for _ in range(50):
        order("created")
    assert plan_limits.active_plan(user["org_id"])["plan_id"] == "monitoring-growth"


# ---------------------------------------------------------------- accounts
def test_deactivated_email_gets_a_clear_answer_and_leaves_no_empty_org():
    c, user = _signup()
    assert c.post("/api/v1/auth/delete-account", json={"password": PASSWORD}).status_code == 200
    orgs = get_store().platform_overview()["organizations"]["total"]
    r = _client().post("/api/v1/auth/signup", json={"full_name": "Back Again", "email": user["email"],
                                                    "password": PASSWORD, "organization_name": "Back"})
    assert r.status_code == 400 and "deactivated" in r.json()["detail"]
    assert get_store().platform_overview()["organizations"]["total"] == orgs


def test_reactivating_an_org_does_not_bring_back_removed_members():
    owner, user = _signup()
    _, removed = _member(owner, "admin")
    _, kept = _member(owner, "viewer")
    assert owner.delete(f"/api/v1/orgs/me/members/{removed['user_id']}").status_code == 200
    store = get_store()
    store.set_org_active(user["org_id"], False)
    store.set_org_active(user["org_id"], True)
    assert store.get_user(kept["user_id"]).is_active and store.get_user(user["user_id"]).is_active
    assert store.get_user(removed["user_id"]).is_active is False


def test_admin_cannot_demote_owner_and_last_owner_stays():
    owner, user = _signup()
    admin, _ = _member(owner, "admin")
    url = f"/api/v1/orgs/me/members/{user['user_id']}"
    assert admin.patch(url, json={"role": "viewer"}).status_code == 400
    assert owner.patch(url, json={"role": "viewer"}).status_code == 400
    assert get_store().get_user(user["user_id"]).role.value == "owner"


def test_login_failures_are_shared_between_servers():
    _, user = _signup()
    c = _client()
    for _ in range(5):
        c.post("/api/v1/auth/login", json={"email": user["email"], "password": "WrongPass1"})
    other = IdentityStore(get_store().path)
    try:
        assert other.auth_failures(f"login:{user['email']}", 900) == 5
    finally:
        other.close()


def test_reset_link_works_once_and_retires_older_links():
    _, user = _signup()
    old, new = service.request_password_reset(user["email"]), service.request_password_reset(user["email"])
    service.reset_password(new, "ChangedPass2")
    for token in (old, new):
        with pytest.raises(ValueError):
            service.reset_password(token, "ChangedPass3")


# ---------------------------------------------------------------- two-factor
def _enable_mfa(c):
    secret = c.post("/api/v1/auth/2fa/setup").json()["secret"]
    assert c.post("/api/v1/auth/2fa/enable", json={"code": mfa.totp(secret)}).status_code == 200


def test_wrong_codes_are_limited_across_challenges():
    c, user = _signup()
    _enable_mfa(c)
    for _ in range(mfa.FAILURE_LIMIT):
        challenge = mfa.start_challenge(user["user_id"])
        with pytest.raises(mfa.MfaError, match="not right"):
            mfa.complete_challenge(challenge, "abc", None)
    with pytest.raises(mfa.MfaError, match="15 minutes"):
        mfa.complete_challenge(mfa.start_challenge(user["user_id"]), "abc", None)


def test_mfa_reset_cannot_skip_the_code_or_target_an_owner():
    owner, user = _signup()
    _enable_mfa(owner)
    admin, admin_user = _member(owner, "admin")
    assert owner.delete(f"/api/v1/orgs/me/members/{user['user_id']}/mfa").status_code == 409
    assert admin.delete(f"/api/v1/orgs/me/members/{user['user_id']}/mfa").status_code == 403
    assert mfa.is_enabled(user["user_id"])
    assert owner.delete(f"/api/v1/orgs/me/members/{admin_user['user_id']}/mfa").status_code == 200


def test_linked_account_password_does_not_bypass_required_two_factor():
    owner, user = _signup()
    _enable_mfa(owner)
    _, member = _member(owner, "viewer")
    mfa.set_org_requires(user["org_id"], True, user["user_id"])
    get_store().link_oauth(member["user_id"], "google", uuid.uuid4().hex)
    r = _client().post("/api/v1/auth/login", json={"email": member["email"], "password": PASSWORD})
    assert r.status_code == 401 and "Google" in r.json()["detail"]


def test_docs_basic_auth_with_two_factor_is_refused_and_keeps_no_session():
    c, user = _signup()
    count = lambda: get_store()._one("SELECT COUNT(*) AS n FROM sessions WHERE user_id = ?", (user["user_id"],))["n"]  # noqa: E731
    assert count() == 1
    assert _client().get("/docs", auth=(user["email"], PASSWORD)).status_code == 200
    assert count() == 1
    _enable_mfa(c)
    assert _client().get("/docs", auth=(user["email"], PASSWORD)).status_code == 403


# ---------------------------------------------------------------- single sign-on
def test_sign_in_page_cannot_be_used_for_script_injection(monkeypatch):
    from app.identity import oauth_service

    async def profile(provider, code, state, binding_cookie=None):
        return ({"provider": "google", "oauth_id": uuid.uuid4().hex, "full_name": "Google User",
                 "email": f"g_{uuid.uuid4().hex[:8]}@example.com"},
                oauth_service.safe_redirect_path("/</script><script>alert(1)</script>"))

    monkeypatch.setattr(oauth_service, "exchange_and_get_profile", profile)
    page = _client().get("/api/v1/auth/oauth/google/callback?code=c&state=s").text
    assert "Signed in successfully" in page and "<script>alert(1)" not in page


@pytest.mark.parametrize("path", ["/\t/evil.com", "/\n/evil.com"])
def test_control_characters_cannot_make_an_open_redirect(path):
    from app.identity.oauth_service import safe_redirect_path
    from app.identity.saml import _safe_relay

    assert safe_redirect_path(path) == "/" and _safe_relay(path) == "/"


@pytest.fixture()
def idp():
    owner, user = _signup()
    c = _client()
    c.headers["Authorization"] = f"Bearer {owner.post('/api/v1/orgs/scim/tokens').json()['bearer_token']}"
    return c, user


def _provision(c):
    return c.post("/api/v1/scim/v2/Users", json={"userName": f"s_{uuid.uuid4().hex[:8]}@example.com",
                                                 "displayName": "Scim User"}).json()["id"]


def test_scim_replace_members_removes_people_left_out(idp):
    c, _ = idp
    a, b = _provision(c), _provision(c)
    url = "/api/v1/scim/v2/Groups/admin"

    def members(op):
        return {m["value"] for m in c.patch(url, json={"Operations": [op]}).json()["members"]}

    assert members({"op": "add", "path": "members", "value": [{"value": a}, {"value": b}]}) == {a, b}
    # a filter this server cannot read must not be taken for "remove everybody"
    assert members({"op": "remove", "path": "members[value eq 'x']"}) == {a, b}
    assert members({"op": "replace", "path": "members", "value": [{"value": b}]}) == {b}
    assert get_store().get_user(a).role.value == "viewer"
    assert members({"op": "remove", "path": "members"}) == set()


def test_scim_token_stops_with_the_organization(idp):
    c, user = idp
    assert c.get("/api/v1/scim/v2/Users").status_code == 200
    get_store().deactivate_org(user["org_id"])
    assert c.get("/api/v1/scim/v2/Users").status_code == 401


def test_saml_config_failure_is_reported_not_hidden(monkeypatch):
    from app.identity import sso

    def down():
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(sso, "_get_sso_conn", down)
    with pytest.raises(sqlite3.OperationalError):
        sso._persist_saml_config("org_x", {"idp_entity_id": "i", "sso_url": "https://i", "updated_at": "t"})
    with pytest.raises(sqlite3.OperationalError):
        sso.get_saml_config("org_x")


# ---------------------------------------------------------------- workspaces, radar, audit log
def test_workspace_is_private_and_duplicate_name_keeps_the_first():
    c, _ = _signup()
    other, _ = _signup()
    ws = c.post("/api/v1/workspaces", json={"name": "Europe"}).json()
    assert c.post(f"/api/v1/workspaces/{ws['id']}/domains", json={"hostname": "https://acme.com"}).status_code == 200
    assert c.post("/api/v1/workspaces", json={"name": "Europe"}).status_code == 409
    assert len(c.get(f"/api/v1/workspaces/{ws['id']}/domains").json()["domains"]) == 1
    assert other.get(f"/api/v1/workspaces/{ws['id']}/domains").status_code == 404


def test_domain_history_shows_every_new_audit(monkeypatch):
    from app.api.routes.platform import workspaces

    c, user = _signup()
    ws = c.post("/api/v1/workspaces", json={"name": "Main"}).json()["id"]
    dom = c.post(f"/api/v1/workspaces/{ws}/domains", json={"hostname": "acme.com"}).json()["id"]
    ids: list[str] = []  # newest first, as the repository returns them
    monkeypatch.setattr(workspaces, "orchestrator", types.SimpleNamespace(
        repository=types.SimpleNamespace(list_run_summaries=lambda **k: [
            {"analysis_id": i, "status": "completed", "created_at": i} for i in ids]),
        get_run=lambda i: types.SimpleNamespace(org_id=user["org_id"], report=types.SimpleNamespace(overall_score=50))))
    base = f"/api/v1/workspaces/{ws}/domains/{dom}"
    for n in range(1, 4):
        ids.insert(0, f"an_{n}")
        assert [r["audit_id"] for r in c.get(f"{base}/history").json()["runs"]] == [f"an_{i}" for i in range(1, n + 1)]
    diff = c.get(f"{base}/diff").json()
    assert (diff["baseline_audit_id"], diff["current_audit_id"]) == ("an_2", "an_3")
    assert c.get(f"{base}/diff?audit_id=an_missing").status_code == 404


def test_radar_subscription_is_visible_on_every_server_and_org_scoped(tmp_path, monkeypatch):
    from app.core.monitoring.radar import RadarService
    from app.geo.pipeline_store import geo_pipeline_store

    a, b = RadarService(str(tmp_path / "radar.db")), RadarService(str(tmp_path / "radar.db"))
    assert b.list_subscriptions("org_a") == []
    sub = a.create_subscription("https://acme.com", org_id="org_a")
    asked = []
    monkeypatch.setattr(geo_pipeline_store, "get_latest_snapshot", lambda domain, org_id=None: asked.append(org_id))
    b.run_pulse_check(sub.subscription_id, new_scores={"human": 50.0})
    assert asked == ["org_a"]
    assert len(a.get_subscription(sub.subscription_id).history) == 1


def test_enterprise_rows_satisfy_their_foreign_key(tmp_path, monkeypatch):
    """PostgreSQL enforces these references; SQLite does once foreign_keys is on."""
    from app.core.security import enterprise_audit_logger as audit

    real = audit.db_connect

    def strict(*a, **k):
        conn = real(*a, **k)
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    monkeypatch.setattr(audit, "db_connect", strict)
    log = audit.EnterpriseAuditLogger(str(tmp_path / "ent.db"))
    org = f"org_{uuid.uuid4().hex[:8]}"
    for _ in range(3):
        log.log_event(org, "x", "y")
    audit._LOCAL_LOGS_CACHE.clear()
    assert len(log.list_logs(org)) == 3 and len(log.list_logs(org, limit=2)) == 2


# ---------------------------------------------------------------- network
def test_internal_ipv6_address_behind_a_public_ipv4_is_blocked(monkeypatch):
    from app.core.security import ssrf

    def fake(host, port, family=0, *a, **k):
        rows = [(socket.AF_INET, 1, 6, "", ("93.184.216.34", 0)), (socket.AF_INET6, 1, 6, "", ("::1", 0, 0, 0))]
        return [r for r in rows if family in (0, r[0])]

    ssrf._resolve_hostname_ips.cache_clear()
    monkeypatch.setattr(ssrf.socket, "getaddrinfo", fake)
    assert ssrf.is_safe_url("https://dual.example.test/")[0] is False
    ssrf._resolve_hostname_ips.cache_clear()


def test_nat64_addresses_are_judged_by_the_ipv4_inside():
    from app.core.security.ssrf import is_safe_url

    assert is_safe_url("http://[64:ff9b::5db8:d822]/")[0] is True  # 93.184.216.34
    assert is_safe_url("http://[64:ff9b::7f00:1]/")[0] is False  # 127.0.0.1


@pytest.mark.parametrize("mode", ["async", "sync"])
def test_connection_uses_the_checked_address_not_a_second_lookup(monkeypatch, mode):
    from app.core.security import safe_http, ssrf

    answers = [("93.184.216.34",), ("127.0.0.1",)]
    monkeypatch.setattr(ssrf, "_resolve_hostname_ips", lambda h: answers.pop(0) if len(answers) > 1 else answers[0])
    dialled = []

    def dial(host, *a, **k):
        dialled.append(host)
        raise safe_http.httpcore.ConnectError("no network in tests")

    async def adial(host, *a, **k):
        dial(host)

    guard = safe_http.SSRFGuardTransport() if mode == "async" else safe_http.SSRFGuardSyncTransport()
    backend = guard._inner._pool._network_backend
    monkeypatch.setattr(backend._inner, "connect_tcp", adial if mode == "async" else dial)
    with pytest.raises(httpx.ConnectError, match="Blocked"):
        if mode == "async":
            async def go():
                async with httpx.AsyncClient(transport=guard) as c:
                    await c.get("http://rebind.example.test/")
            asyncio.run(go())
        else:
            with httpx.Client(transport=guard) as c:
                c.get("http://rebind.example.test/")
    assert dialled == []


def test_error_report_limit_ignores_a_forged_forwarded_header(monkeypatch):
    from app.api.routes.platform import client_errors
    from app.data_platform import client_errors as sink

    monkeypatch.setattr(sink, "record", lambda *a, **k: "fp")
    client_errors._seen.clear()
    c = _client()
    codes = [c.post("/api/v1/client-errors", json={"kind": "error", "message": "x"},
                    headers={"X-Forwarded-For": f"198.51.100.{i}"}).status_code for i in range(client_errors._PER_IP + 1)]
    client_errors._seen.clear()
    assert codes[-1] == 429 and codes[0] == 202


def test_code_and_contact_endpoints_have_their_own_limits():
    from app.core.security.abuse_guard import match_rule

    assert match_rule("POST", "/api/v1/auth/2fa/disable")[0] == "auth_recheck"
    assert match_rule("POST", "/api/v1/auth/delete-account")[0] == "auth_recheck"
    assert match_rule("POST", "/api/v1/contact")[0] == "contact"
    assert match_rule("GET", "/api/v1/auth/2fa")[0] == "api_default"
