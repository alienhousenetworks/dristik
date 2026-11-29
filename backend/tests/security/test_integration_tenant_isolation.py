"""Integration tenant isolation (Integration Manual v3.0, section 24, stage 4).

Two organizations, org_alpha and org_beta. Nothing one connects may be read,
borrowed or attached by the other, and no unscoped call may reach a tenant's
stored credentials.
"""
from __future__ import annotations

import asyncio
import base64
import json
import time
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.connectors.base.models import ConnectorCredentials
from app.connectors.store import connector_store
from app.core.config import settings
from app.domain.enums import ConnectorHealthStatus, ConnectorType, MetricProvenanceState

SECRET = "test-oauth-state-signing-secret-0123456789abcdef"


def _org(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


@pytest.fixture
def alpha_dataforseo():
    org_alpha = _org("org_alpha")
    integ = connector_store.add_integration(
        provider=ConnectorType.DATAFORSEO,
        name="DataForSEO (alpha)",
        target_url="https://alpha.example",
        credentials=ConnectorCredentials(
            provider=ConnectorType.DATAFORSEO,
            credential_mode="byok",
            username="alpha-login",
            app_password="alpha-secret",
        ),
        org_id=org_alpha,
        settings={"credential_mode": "byok"},
    )
    integ.status = ConnectorHealthStatus.CONNECTED
    connector_store.persist(integ)
    yield org_alpha
    connector_store.delete_integration(integ.integration_id)


@pytest.fixture
def alpha_ga4():
    org_alpha = _org("org_alpha")
    integ = connector_store.add_integration(
        provider=ConnectorType.GOOGLE_ANALYTICS_4,
        name="GA4 (alpha)",
        target_url="https://alpha.example",
        credentials=ConnectorCredentials(
            provider=ConnectorType.GOOGLE_ANALYTICS_4,
            api_key=json.dumps({"type": "oauth2", "access_token": "alpha-token", "property_id": "111"}),
        ),
        org_id=org_alpha,
        settings={"property_id": "111"},
    )
    integ.status = ConnectorHealthStatus.CONNECTED
    connector_store.persist(integ)
    yield org_alpha
    connector_store.delete_integration(integ.integration_id)


# --- Test A: connection ownership (DataForSEO credentials) -------------------

def test_dataforseo_unscoped_lookup_never_borrows_a_tenant_key(alpha_dataforseo):
    from app.connectors.dataforseo.dataforseo_provider import resolve_dataforseo_credentials

    with patch.object(settings, "DATAFORSEO_LOGIN", None), patch.object(settings, "DATAFORSEO_PASSWORD", None):
        login, password, _ = resolve_dataforseo_credentials(org_id=None)
        assert (login, password) != ("alpha-login", "alpha-secret")
        login, password, _ = resolve_dataforseo_credentials(org_id=_org("org_beta"))
        assert (login, password) != ("alpha-login", "alpha-secret")
        # The owner still gets its own key.
        login, password, mode = resolve_dataforseo_credentials(org_id=alpha_dataforseo)
        assert (login, password, mode) == ("alpha-login", "alpha-secret", "byok")


def test_dataforseo_provider_for_beta_is_not_connected(alpha_dataforseo):
    from app.connectors.dataforseo.dataforseo_provider import KeywordAndBacklinkProvider

    with patch.object(settings, "DATAFORSEO_LOGIN", None), patch.object(settings, "DATAFORSEO_PASSWORD", None):
        assert KeywordAndBacklinkProvider(org_id=_org("org_beta")).is_connected is False
        assert KeywordAndBacklinkProvider().is_connected is False


# --- Test B: analytics isolation ---------------------------------------------

def test_ga4_data_of_alpha_is_invisible_to_beta(alpha_ga4):
    from app.connectors.google.google_connectors import ga4_connector
    from app.connectors.google.google_report import load_analytics

    summary = ga4_connector.fetch_performance("alpha.example", org_id=_org("org_beta"))
    assert summary.connected is False
    assert summary.provenance == MetricProvenanceState.NOT_CONFIGURED
    assert summary.sessions_30d is None

    assert ga4_connector.fetch_performance("alpha.example").connected is False
    assert load_analytics("alpha.example") == {"state": "NOT_CONNECTED"}
    assert ga4_connector.is_connected_for(_org("org_beta")) is False
    assert ga4_connector.is_connected_for(alpha_ga4) is True


def test_ga4_has_no_platform_property_fallback():
    from app.connectors.google.google_connectors import GoogleAnalytics4Connector

    with patch.object(settings, "GA4_PROPERTY_ID", "999999"):
        connector = GoogleAnalytics4Connector()
        assert connector.property_id is None
        assert connector.fetch_performance("x.example", org_id=_org("org_beta")).connected is False


def test_telemetry_service_without_org_has_no_tenant_connectors(alpha_dataforseo):
    service = connector_store.get_telemetry_service(org_id=None)
    package = asyncio.run(service.fetch_all_telemetry("alpha.example"))
    seo = package.results["external_seo"]
    assert seo.is_connected is False
    assert seo.metrics.get("referring_domains") is None


# --- Unauthenticated routes ---------------------------------------------------

@pytest.mark.parametrize(
    "method,path",
    [
        ("get", "/api/v1/integrations/gsc/performance?domain=example.com"),
        ("get", "/api/v1/integrations/ga4/performance?domain=example.com"),
        ("get", "/api/v1/integrations/keywords?domain=example.com"),
        ("get", "/api/v1/integrations/backlinks?domain=example.com"),
        ("get", "/api/v1/integrations/telemetry/example.com"),
        ("get", "/api/v1/integrations/crux/example.com"),
        ("post", "/api/v1/integrations/gsc/connect"),
    ],
)
def test_integration_data_routes_require_sign_in(method, path):
    client = TestClient(_app())
    kwargs = {"json": {"credentials_json_path": "/etc/passwd"}} if method == "post" else {}
    res = getattr(client, method)(path, **kwargs)
    assert res.status_code == 401


# --- Fake metrics -------------------------------------------------------------

def test_external_seo_connector_returns_no_invented_metrics():
    from app.connectors.external_seo.connector import ExternalSeoConnector

    with patch.object(settings, "DATAFORSEO_LOGIN", "platform"), patch.object(settings, "DATAFORSEO_PASSWORD", "platform"):
        # "auto" with no tenant credentials must not silently use platform keys.
        connector = ExternalSeoConnector(ConnectorCredentials(provider=ConnectorType.DATAFORSEO))
        result = asyncio.run(connector.fetch_telemetry("example.com"))
    assert result.is_connected is False
    assert result.status == "NOT_CONNECTED"
    assert all(v is None for k, v in result.metrics.items() if k != "top_referring_domains")


def test_no_hardcoded_backlink_fixture_in_source():
    source = Path(__file__).resolve().parents[2] / "app" / "connectors" / "external_seo" / "connector.py"
    text = source.read_text(encoding="utf-8")
    for fixture in ("184", "3420", "producthunt.com", "techcrunch.com"):
        assert fixture not in text


def test_external_seo_health_requires_a_live_call():
    from app.connectors.external_seo.connector import ExternalSeoConnector

    class _Resp:
        status_code = 401

        def json(self):
            return {}

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, *a, **k):
            return _Resp()

    connector = ExternalSeoConnector(ConnectorCredentials(
        provider=ConnectorType.DATAFORSEO, credential_mode="byok", username="u", app_password="p",
    ))
    with patch("app.connectors.external_seo.connector.httpx.AsyncClient", _Client):
        health = asyncio.run(connector.test_connection())
    assert health.authenticated is False
    assert health.status == ConnectorHealthStatus.UNAUTHORIZED


# --- Test C: connector OAuth state ---------------------------------------------

def _app():
    from app.main import app
    return app


def _signup(client: TestClient, label: str) -> dict:
    email = f"{label}_{uuid.uuid4().hex[:8]}@example.com"
    res = client.post("/api/v1/auth/signup", json={
        "full_name": f"{label} Owner",
        "email": email,
        "password": "OwnerPass1",
        "organization_name": f"{label} Org",
    })
    assert res.status_code == 200, res.text
    return res.json()["user"]


def test_connector_oauth_callback_rejects_state_from_another_user():
    from app.connectors import oauth_providers

    with patch.object(settings, "AUTH_SECRET", SECRET), \
         patch.object(settings, "GITHUB_CLIENT_ID", "cid"), \
         patch.object(settings, "GITHUB_CLIENT_SECRET", "csec"):
        alpha = TestClient(_app(), base_url="https://testserver")
        alpha_user = _signup(alpha, "alpha")
        beta = TestClient(_app(), base_url="https://testserver")
        _signup(beta, "beta")

        state = oauth_providers._sign({
            "provider": "github",
            "domain": "",
            "shop": "",
            "property_id": "",
            "repository": "",
            "redirect_uri": "https://testserver/api/v1/connectors/oauth/callback",
            "org_id": alpha_user["org_id"],
            "user_id": alpha_user["user_id"],
        })

        async def _never(*a, **k):
            raise AssertionError("token exchange must not run for a foreign session")

        with patch.object(oauth_providers, "_exchange", _never):
            res = beta.get(f"/api/v1/connectors/oauth/callback?code=real-code&state={state}")
        assert res.status_code == 200
        assert "not started by the signed-in user" in res.text


def test_connector_oauth_state_is_single_use_and_signed():
    from app.connectors import oauth_providers

    with patch.object(settings, "AUTH_SECRET", SECRET):
        state = oauth_providers._sign({"provider": "github", "org_id": "org_x", "user_id": "u"})
        oauth_providers._unsign(state)
        with pytest.raises(HTTPException):
            oauth_providers._unsign(state)  # replay
        raw, sig = oauth_providers._sign({"provider": "github", "org_id": "org_x"}).split(".", 1)
        tampered = json.loads(base64.urlsafe_b64decode(raw))
        tampered["org_id"] = "org_victim"
        forged = base64.urlsafe_b64encode(json.dumps(tampered).encode()).decode() + "." + sig
        with pytest.raises(HTTPException):
            oauth_providers._unsign(forged)


@pytest.mark.parametrize("shop", [
    "evil.com?.myshopify.com",
    "evil.com#.myshopify.com",
    "evil.com/.myshopify.com",
    "user@evil.com",
    "evil.myshopify.com.attacker.com",
    "store.myshopify.com:8443",
    "",
])
def test_shopify_host_rejects_non_shopify_hosts(shop):
    from app.connectors.oauth_providers import _shop_host

    with pytest.raises(HTTPException):
        _shop_host(shop)


def test_shopify_host_accepts_real_store():
    from app.connectors.oauth_providers import _shop_host

    assert _shop_host("https://My-Store.myshopify.com/admin") == "my-store.myshopify.com"
    assert _shop_host("my-store") == "my-store.myshopify.com"


# --- SSO state ------------------------------------------------------------------

def test_sso_state_requires_secret_and_expires():
    from app.identity import oauth_service

    with patch.object(settings, "AUTH_SECRET", ""):
        with pytest.raises(HTTPException) as caught:
            oauth_service._sign_state({"provider": "google"})
        assert caught.value.status_code == 503

    with patch.object(settings, "AUTH_SECRET", SECRET):
        expired = oauth_service._sign_state({"provider": "google", "nonce": "n", "exp": int(time.time()) - 1})
        with pytest.raises(HTTPException):
            oauth_service._unsign_state(expired)


def test_sso_nonce_is_bound_to_browser_and_single_use():
    from app.identity import oauth_service

    with patch.object(settings, "AUTH_SECRET", SECRET):
        nonce = uuid.uuid4().hex
        saved = {"provider": "google", "nonce": nonce, "exp": int(time.time()) + 300}
        with pytest.raises(HTTPException):
            oauth_service._consume_nonce(saved, None)
        with pytest.raises(HTTPException):
            oauth_service._consume_nonce(saved, "wrong")
        good = oauth_service.binding_digest(nonce)
        oauth_service._consume_nonce(saved, good)
        with pytest.raises(HTTPException):
            oauth_service._consume_nonce(saved, good)  # replay


@pytest.mark.parametrize("target,expected", [
    ("/dashboard", "/dashboard"),
    ("https://evil.example", "/"),
    ("//evil.example", "/"),
    ("javascript:alert(1)", "/"),
    ("", "/"),
])
def test_sso_redirect_is_same_site_only(target, expected):
    from app.identity.oauth_service import safe_redirect_path

    assert safe_redirect_path(target) == expected


def test_sso_never_auto_links_to_a_password_account():
    from app.identity import service

    client = TestClient(_app(), base_url="https://testserver")
    user = _signup(client, "victim")
    with pytest.raises(ValueError):
        service.oauth_login_or_signup(
            provider="google",
            oauth_id=f"google-{uuid.uuid4().hex}",
            email=user["email"],
            full_name="Attacker",
        )


# --- SEO connector workspace scope -------------------------------------------

def test_seo_connector_credentials_require_org():
    from app.connectors.seo_connector_manager import seo_connector_manager

    assert seo_connector_manager.get_decrypted_credentials("pagespeed_crux", workspace_id="ws_any") is None


def test_seo_connector_routes_reject_foreign_workspace():
    client = TestClient(_app(), base_url="https://testserver")
    _signup(client, "seo")
    res = client.get("/api/v1/seo/connectors?workspace_id=ws_someone_else")
    assert res.status_code == 404
