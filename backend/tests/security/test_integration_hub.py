"""Phase 2: unified credential store, honest status, catalog connect API and built-in metering."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import uuid
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.connectors import catalog as cat
from app.connectors import crypto_keyring, gateway, probes
from app.connectors.base.models import ConnectorCredentials
from app.connectors.integration_status import compute_status
from app.connectors.store import connector_store
from app.core.config import settings
from app.domain.enums import ConnectorHealthStatus, ConnectorType, IntegrationStatus
from app.domain.models import Integration


def _key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def _app():
    from app.main import app
    return app


def _signup(client: TestClient, label: str) -> dict:
    res = client.post("/api/v1/auth/signup", json={
        "full_name": f"{label} Owner",
        "email": f"{label}_{uuid.uuid4().hex[:8]}@example.com",
        "password": "OwnerPass1",
        "organization_name": f"{label} Org",
    })
    assert res.status_code == 200, res.text
    return res.json()["user"]


def _ok(*_a, **_k):
    async def _inner(*_a2, **_k2):
        return probes.ProbeResult(True, probes.OK, "Provider accepted the API key.")
    return _inner


async def _probe_ok(_key, _values):
    return probes.ProbeResult(True, probes.OK, "Provider accepted the API key.")


async def _probe_rejected(_key, _values):
    return probes.ProbeResult(False, probes.AUTH_FAILED, "Provider rejected these credentials (HTTP 401).")


# --- Keyring -------------------------------------------------------------------

def test_keyring_accepts_fernet_and_hex_keys_and_rejects_passphrases():
    assert len(crypto_keyring.parse_key(_key())) == 32
    assert len(crypto_keyring.parse_key(os.urandom(32).hex())) == 32
    with pytest.raises(crypto_keyring.CredentialKeyError):
        crypto_keyring.parse_key("correct horse battery staple")


def test_keyring_rotation_keeps_old_rows_readable_and_flags_them():
    old, new = _key(), _key()
    with patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", old), \
         patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY_PREVIOUS", None):
        sealed = crypto_keyring.encrypt("secret")
        assert sealed.startswith("v2:")
    with patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", new), \
         patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY_PREVIOUS", old):
        assert crypto_keyring.decrypt(sealed) == "secret"
        assert crypto_keyring.needs_reencrypt(sealed) is True
        assert crypto_keyring.needs_reencrypt(crypto_keyring.encrypt("secret")) is False
    with patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", new), \
         patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY_PREVIOUS", None):
        with pytest.raises(crypto_keyring.CredentialKeyError):
            crypto_keyring.decrypt(sealed)


def test_production_refuses_to_store_credentials_without_a_key():
    with patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", None), patch.object(settings, "ENVIRONMENT", "production"):
        with pytest.raises(crypto_keyring.CredentialKeyError):
            crypto_keyring.encrypt("secret")


def test_crux_without_a_stored_customer_key_uses_the_deployment_key():
    from app.api.routes.integrations import hub

    class _Integ:
        integration_id = "int_crux_auto"
        provider = ConnectorType.CRUX
        settings: dict = {}

    creds = ConnectorCredentials(provider=ConnectorType.CRUX, credential_mode="auto")
    spec = cat.get_spec("crux")
    assert spec is not None
    with patch.object(hub.connector_store, "get_credentials", return_value=creds), \
         patch.object(cat.ProviderSpec, "builtin_configured", return_value=True), \
         patch.object(cat.ProviderSpec, "builtin_values", return_value={"api_key": "platform-key"}):
        assert hub._mode_of(_Integ()) == cat.BUILTIN
        assert hub._values_for_probe(spec, _Integ()) == {"api_key": "platform-key"}


def test_byok_probe_reads_api_key_stored_on_the_credential():
    from app.api.routes.integrations import hub

    class _Integ:
        integration_id = "int_crux_byok"
        provider = ConnectorType.CRUX
        settings: dict = {}

    creds = ConnectorCredentials(provider=ConnectorType.CRUX, credential_mode="byok", api_key="customer-key")
    spec = cat.get_spec("crux")
    assert spec is not None
    with patch.object(hub.connector_store, "get_credentials", return_value=creds):
        assert hub._mode_of(_Integ()) == cat.BYOK
        assert hub._values_for_probe(spec, _Integ())["api_key"] == "customer-key"


def test_provider_probe_retries_once_after_connect_timeout():
    calls = {"n": 0}

    class _Resp:
        status_code = 200

        def json(self):
            return {"tasks": [{"status_code": 20000}]}

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def request(self, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise httpx.ConnectTimeout("timed out")
            return _Resp()

    with patch.object(probes.httpx, "AsyncClient", _Client):
        result = asyncio.run(probes.probe_dataforseo({"login": "user", "password": "secret"}))
    assert calls["n"] == 2
    assert result.ok is True
    assert result.code == probes.OK


def test_google_probe_timeout_is_unavailable_instead_of_500():
    from app.api.routes.integrations import hub

    class _Integ:
        integration_id = "int_ga4"
        settings: dict = {}

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            raise httpx.ConnectTimeout("timed out")

    with patch.object(hub, "_oauth_token_payload", return_value={"access_token": "tok", "refresh_token": ""}), \
         patch.object(hub.httpx, "AsyncClient", _Client):
        result = asyncio.run(hub._google_oauth_probe(_Integ(), "https://analyticsadmin.googleapis.com/v1beta/accountSummaries", "Google Analytics"))
    assert result.ok is False
    assert result.code == probes.UNAVAILABLE
    assert "ConnectTimeout" in result.message


def test_verification_save_reports_missing_encryption_key_as_503():
    """A live provider check must not become HTTP 500 when the result cannot be encrypted."""
    from fastapi import HTTPException

    from app.api.routes.integrations import hub

    class _Integ:
        settings: dict = {}
        status = None

    def boom(_integ):
        raise crypto_keyring.CredentialKeyError("Set CREDENTIAL_ENCRYPTION_KEY before storing customer credentials.")

    with patch.object(hub.connector_store, "persist", boom):
        with pytest.raises(HTTPException) as exc:
            hub._apply_result(_Integ(), probes.ProbeResult(True, probes.OK, "Google Search Console accepted the authorization."))
    assert exc.value.status_code == 503
    assert "CREDENTIAL_ENCRYPTION_KEY" in str(exc.value.detail)


def test_store_reencrypts_legacy_rows_on_load(tmp_path):
    from app.connectors.store import ConnectorStore

    db = str(tmp_path / "store.db")
    with patch.object(settings, "AUTH_DATABASE_PATH", db), patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", None):
        store = ConnectorStore()
        integ = store.add_integration(
            provider=ConnectorType.DATAFORSEO, name="d", target_url="x",
            credentials=ConnectorCredentials(provider=ConnectorType.DATAFORSEO, username="u", app_password="p"),
            org_id="org_rekey",
        )
    key = _key()
    with patch.object(settings, "AUTH_DATABASE_PATH", db), patch.object(settings, "CREDENTIAL_ENCRYPTION_KEY", key):
        reloaded = ConnectorStore()
        assert reloaded.get_credentials(integ.integration_id).app_password == "p"
        import sqlite3
        with sqlite3.connect(db) as conn:
            raw = conn.execute("SELECT credentials_json FROM connector_integrations").fetchone()[0]
        assert raw.startswith("v2:")


def test_store_reloads_changes_made_by_another_worker(tmp_path):
    from app.connectors.store import ConnectorStore

    db = str(tmp_path / "store.db")
    with patch.object(settings, "AUTH_DATABASE_PATH", db):
        worker_a, worker_b = ConnectorStore(), ConnectorStore()
        integ = worker_a.add_integration(
            provider=ConnectorType.CRUX, name="c", target_url="x",
            credentials=ConnectorCredentials(provider=ConnectorType.CRUX, api_key="k"), org_id="org_workers",
        )
        assert [i.integration_id for i in worker_b.list_integrations("org_workers")] == [integ.integration_id]
        worker_a.delete_integration(integ.integration_id)
        assert worker_b.list_integrations("org_workers") == []


# --- Honest status ---------------------------------------------------------------

def _integ(**settings_dict) -> Integration:
    return Integration(
        integration_id="int_x", org_id="org_status", provider=ConnectorType.DATAFORSEO, name="d",
        target_url="x", created_at="2026-11-29T00:00:00+00:00", status=ConnectorHealthStatus.CONNECTED,
        settings=settings_dict,
    )


def test_status_requires_live_verification_and_sync():
    spec = cat.get_spec("dataforseo")
    assert compute_status(spec, _integ()) == IntegrationStatus.CONNECTED
    assert compute_status(spec, _integ(last_verified_at="t")) == IntegrationStatus.VERIFIED
    assert compute_status(spec, _integ(last_verified_at="t", last_sync_ok_at="t")) == IntegrationStatus.OPERATIONAL
    assert compute_status(spec, _integ(last_error_code=probes.RATE_LIMITED)) == IntegrationStatus.RATE_LIMITED
    assert compute_status(spec, None) in (IntegrationStatus.NOT_CONNECTED, IntegrationStatus.NOT_CONFIGURED)


def test_platform_env_key_never_marks_a_tenant_connected():
    spec = cat.get_spec("dataforseo")
    with patch.object(settings, "DATAFORSEO_LOGIN", "platform"), patch.object(settings, "DATAFORSEO_PASSWORD", "platform"):
        assert spec.builtin_configured() is True
        assert compute_status(spec, None) == IntegrationStatus.NOT_CONNECTED


def test_common_crawl_is_not_a_fake_connection():
    from app.connectors.authority.providers.backlinks import CommonCrawlProvider
    assert CommonCrawlProvider().application_credentials() is None


def test_catalog_entries_are_well_formed():
    for spec in cat.CATALOG.values():
        assert spec.modes, spec.key
        if cat.BYOK in spec.modes:
            assert spec.byok_fields and spec.probe, spec.key
            assert spec.probe in probes.PROBES, spec.key
        if cat.OAUTH in spec.modes:
            assert spec.oauth is not None, spec.key
        if cat.BUILTIN in spec.modes:
            assert spec.builtin_env, spec.key


# --- Connect API -------------------------------------------------------------------

def test_byok_connect_verifies_before_storing_and_never_returns_secrets():
    client = TestClient(_app(), base_url="https://testserver")
    owner = _signup(client, "hub")
    before = len(connector_store.list_integrations(owner["org_id"]))
    with patch.object(probes, "run_probe", _probe_rejected):
        res = client.post("/api/v1/integrations/connections", json={
            "provider": "ahrefs", "mode": "byok", "values": {"api_key": "ahrefs-secret-123456"},
        })
    assert res.status_code == 400
    assert len(connector_store.list_integrations(owner["org_id"])) == before

    with patch.object(probes, "run_probe", _probe_ok):
        res = client.post("/api/v1/integrations/connections", json={
            "provider": "ahrefs", "mode": "byok", "values": {"api_key": "ahrefs-secret-123456"},
        })
    assert res.status_code == 200, res.text
    assert "ahrefs-secret-123456" not in res.text
    conn = res.json()["connection"]
    assert conn["status"] == "VERIFIED"
    assert conn["secret_hint"] == "…3456"

    catalog = client.get("/api/v1/integrations/catalog").json()
    assert "ahrefs-secret-123456" not in json.dumps(catalog)
    ahrefs = next(p for p in catalog["providers"] if p["key"] == "ahrefs")
    assert ahrefs["status"] == "VERIFIED"


def test_connections_are_invisible_and_untouchable_across_orgs():
    alpha = TestClient(_app(), base_url="https://testserver")
    _signup(alpha, "alpha")
    beta = TestClient(_app(), base_url="https://testserver")
    _signup(beta, "beta")
    with patch.object(probes, "run_probe", _probe_ok):
        created = alpha.post("/api/v1/integrations/connections", json={
            "provider": "semrush", "mode": "byok", "values": {"api_key": "semrush-alpha-key"},
        }).json()["connection"]
    cid = created["id"]
    assert all(c["id"] != cid for c in beta.get("/api/v1/integrations/connections").json()["connections"])
    assert beta.get(f"/api/v1/integrations/connections/{cid}").status_code == 404
    assert beta.post(f"/api/v1/integrations/connections/{cid}/test").status_code == 404
    assert beta.put(f"/api/v1/integrations/connections/{cid}/credentials", json={"values": {"api_key": "x"}}).status_code == 404
    assert beta.delete(f"/api/v1/integrations/connections/{cid}").status_code == 404
    assert alpha.delete(f"/api/v1/integrations/connections/{cid}").status_code == 200


def test_builtin_requires_platform_key_and_stores_no_secret():
    client = TestClient(_app(), base_url="https://testserver")
    owner = _signup(client, "builtin")
    with patch.object(settings, "FIRECRAWL_API_KEY", None):
        res = client.post("/api/v1/integrations/connections", json={"provider": "firecrawl", "mode": "builtin"})
    assert res.status_code == 409
    with patch.object(settings, "FIRECRAWL_API_KEY", "fc-platform"), patch.object(probes, "run_probe", _probe_ok):
        res = client.post("/api/v1/integrations/connections", json={"provider": "firecrawl", "mode": "builtin"})
    assert res.status_code == 200, res.text
    integ = connector_store.get_integration_for_org(res.json()["connection"]["id"], owner["org_id"])
    creds = connector_store.get_credentials(integ.integration_id)
    assert creds.credential_mode == "env" and not creds.api_key and not creds.extra


def test_byok_only_providers_reject_builtin_and_oauth_modes():
    client = TestClient(_app(), base_url="https://testserver")
    _signup(client, "modes")
    assert client.post("/api/v1/integrations/connections", json={"provider": "ahrefs", "mode": "builtin"}).status_code == 400
    assert client.post("/api/v1/integrations/connections", json={"provider": "google_search_console", "mode": "oauth"}).status_code == 400


def test_hub_routes_require_sign_in():
    client = TestClient(_app())
    for path in ("/api/v1/integrations/catalog", "/api/v1/integrations/connections", "/api/v1/integrations/usage"):
        assert client.get(path).status_code == 401


# --- Metering ------------------------------------------------------------------------

def test_builtin_calls_are_charged_and_blocked_when_credits_run_out():
    from app.identity.store import get_store

    client = TestClient(_app(), base_url="https://testserver")
    org_id = _signup(client, "meter")["org_id"]
    store = get_store()
    start = store.get_credit_balance(org_id)
    if start:
        store.debit_credits(org_id, start, reference_id="drain", audit_tier="test", pages_count=1)
    with pytest.raises(gateway.InsufficientCredits):
        gateway.charge(org_id, "dataforseo", "/v3/backlinks/summary/live", gateway.BUILTIN)
    store.add_credits(org_id, 5, entry_type="GRANT", note="test")
    assert gateway.charge(org_id, "dataforseo", "/v3/backlinks/summary/live", gateway.BUILTIN) == 2
    assert store.get_credit_balance(org_id) == 3
    assert gateway.charge(org_id, "dataforseo", "/v3/x", gateway.BYOK) == 0
    assert store.get_credit_balance(org_id) == 3
    summary = gateway.usage_summary(org_id)
    statuses = {(i["mode"], i["status"]) for i in summary["items"]}
    assert ("builtin", "BLOCKED_INSUFFICIENT_CREDITS") in statuses and ("builtin", "OK") in statuses
    with pytest.raises(gateway.BuiltinNotAllowed):
        gateway.charge(None, "dataforseo", "/v3/x", gateway.BUILTIN)


def test_dataforseo_has_no_implicit_platform_fallback():
    from app.connectors.dataforseo.dataforseo_provider import resolve_dataforseo_credentials

    with patch.object(settings, "DATAFORSEO_LOGIN", "platform"), patch.object(settings, "DATAFORSEO_PASSWORD", "platform"):
        login, password, mode = resolve_dataforseo_credentials(org_id=f"org_none_{uuid.uuid4().hex[:6]}")
    assert (login, password, mode) == (None, None, "none")


def test_builtin_dataforseo_request_refunds_when_the_provider_fails():
    from app.connectors.dataforseo.dataforseo_provider import KeywordAndBacklinkProvider
    from app.identity.store import get_store

    client = TestClient(_app(), base_url="https://testserver")
    org_id = _signup(client, "refund")["org_id"]
    store = get_store()
    store.add_credits(org_id, 10, entry_type="GRANT", note="test")
    balance = store.get_credit_balance(org_id)

    class _Resp:
        status_code = 500
        text = "upstream"

    provider = KeywordAndBacklinkProvider(login="platform", password="platform", credential_mode="env", org_id=org_id)
    with patch("httpx.post", return_value=_Resp()):
        with pytest.raises(RuntimeError):
            provider._post("/v3/backlinks/summary/live", [{}])
    assert store.get_credit_balance(org_id) == balance


# --- Legacy routes no longer hand out platform keys ---------------------------------

def test_legacy_connect_rejects_env_mode_for_non_builtin_providers():
    client = TestClient(_app(), base_url="https://testserver")
    _signup(client, "legacy")
    res = client.post("/api/v1/connectors/connect", json={
        "provider": "shopify", "name": "Shop", "target_url": "https://x.myshopify.com", "credential_mode": "env",
    })
    assert res.status_code in (400, 403, 422)
    if res.status_code == 400:
        assert "Built-in credentials are not offered" in res.text


def test_seo_connector_requires_a_passing_probe():
    from app.connectors.seo_connector_manager import ConnectorManager

    manager = ConnectorManager()
    with patch("app.connectors.probes.run_probe_sync", lambda *_a, **_k: probes.ProbeResult(False, probes.AUTH_FAILED, "rejected")):
        with pytest.raises(ValueError):
            manager.connect_provider("pagespeed_crux", {"api_key": "bad"}, workspace_id=f"ws_t_{uuid.uuid4().hex[:6]}", org_id="org_probe")


def test_llm_catalog_connection_must_be_verified_with_a_model():
    from app.connectors import llm_resolver

    org_id = f"org_llm_{uuid.uuid4().hex[:6]}"
    integ = connector_store.add_integration(
        provider=ConnectorType.OPENAI, name="OpenAI", target_url="OpenAI",
        credentials=ConnectorCredentials(provider=ConnectorType.OPENAI, credential_mode="byok", extra={"api_key": "sk-test"}),
        org_id=org_id, settings={"catalog_key": "openai", "credential_mode": "byok"},
    )
    try:
        with pytest.raises(llm_resolver.LlmConnectionError):
            llm_resolver.resolve(integ.integration_id, org_id)  # not verified
        integ.status = ConnectorHealthStatus.CONNECTED
        integ.settings["last_verified_at"] = "2026-11-29T00:00:00+00:00"
        connector_store.persist(integ)
        with pytest.raises(llm_resolver.LlmConnectionError):
            llm_resolver.resolve(integ.integration_id, org_id)  # no model
        integ.settings["model"] = "gpt-test"
        connector_store.persist(integ)
        resolved = llm_resolver.resolve(integ.integration_id, org_id)
        assert (resolved.adapter, resolved.model, resolved.api_key) == ("openai", "gpt-test", "sk-test")
        with pytest.raises(llm_resolver.LlmConnectionError):
            llm_resolver.resolve(integ.integration_id, "org_someone_else")
    finally:
        connector_store.delete_integration(integ.integration_id)


def test_probe_customer_hosts_are_ssrf_checked():
    result = asyncio.run(probes.run_probe("woocommerce", {
        "site_url": "https://127.0.0.1", "consumer_key": "ck", "consumer_secret": "cs",
    }))
    assert result.ok is False and result.code == probes.INVALID_INPUT
    result = asyncio.run(probes.run_probe("wordpress_self_hosted", {
        "site_url": "http://example.com", "username": "u", "app_password": "p",
    }))
    assert result.ok is False and result.code == probes.INVALID_INPUT


def test_authority_keys_reach_the_backlink_pipeline_and_leave_with_the_connection(monkeypatch):
    """A key connected in Integrations must be the one the backlink report uses, and go when removed."""
    from app.connectors.authority.providers.backlinks import AhrefsProvider
    from app.connectors.authority.service import get_service

    monkeypatch.setattr(settings, "EXTERNAL_INTEGRATION_ENCRYPTION_KEY", "unit-test-external-key")
    client = TestClient(_app(), base_url="https://testserver")
    owner = _signup(client, "authority")
    with patch.object(probes, "run_probe", _probe_ok), \
            patch.object(AhrefsProvider, "_probe_key", lambda self, transport, api_key: None):
        res = client.post("/api/v1/integrations/connections", json={
            "provider": "ahrefs", "mode": "byok", "values": {"api_key": "ahrefs-pipeline-key"},
        })
    assert res.status_code == 200, res.text
    assert res.json()["backlink_pipeline"]["status"] == "CONNECTED", res.text
    assert "ahrefs-pipeline-key" not in res.text
    store = get_service().store
    assert any(c["provider"] == "ahrefs" and c["status"] == "CONNECTED" for c in store.public_connections(owner["org_id"]))

    cid = res.json()["connection"]["id"]
    assert client.delete(f"/api/v1/integrations/connections/{cid}").status_code == 200
    assert store.load_secret(owner["org_id"], "ahrefs") is None
