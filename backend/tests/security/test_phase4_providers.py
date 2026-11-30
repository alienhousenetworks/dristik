"""Phase 4: provider correctness, webhooks, commerce/CMS reads, GitHub App, IndexNow, AI referrals."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.connectors import probes
from app.connectors.base.models import ConnectorCredentials
from app.connectors.store import connector_store
from app.core.config import settings
from app.domain.enums import ConnectorHealthStatus, ConnectorType


def _app():
    from app.main import app
    return app


def _signup(client: TestClient) -> dict:
    res = client.post("/api/v1/auth/signup", json={
        "full_name": "P4 Owner", "email": f"p4_{uuid.uuid4().hex[:8]}@example.com",
        "password": "OwnerPass1", "organization_name": "P4 Org",
    })
    assert res.status_code == 200, res.text
    return res.json()["user"]


class _Resp:
    def __init__(self, status=200, body=None, headers=None, text=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self.text = text if text is not None else json.dumps(body)

    def json(self):
        return self._body


class _Client:
    """Minimal async httpx client stand-in returning queued responses and recording calls."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, *a, **k):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def _next(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.responses.pop(0)

    async def get(self, url, **kwargs):
        return await self._next("GET", url, **kwargs)

    async def post(self, url, **kwargs):
        return await self._next("POST", url, **kwargs)


# --- Provider correctness ---------------------------------------------------------

def test_bing_uses_bing_webmaster_oauth_not_entra():
    # Code defaults (a deployment .env may still override these with the old Entra values).
    from app.core.config import Settings
    fields = Settings.model_fields
    assert fields["BING_OAUTH_AUTHORIZE_URL"].default.startswith("https://www.bing.com/webmasters/oauth/")
    assert fields["BING_OAUTH_TOKEN_URL"].default.startswith("https://www.bing.com/webmasters/oauth/")
    assert fields["BING_OAUTH_SCOPE"].default in ("webmaster.read", "webmaster.manage")


def test_bing_get_link_counts_sends_required_page():
    from app.connectors.authority.providers.bing import BingWebmasterProvider

    seen = {}

    class _T:
        def request(self, method, url, headers=None, params=None):
            seen["params"] = params

            class R:
                status_code = 200
                payload = {"d": []}
            return R()

    class _Ctx:
        transport = _T()

    BingWebmasterProvider()._get(_Ctx(), "GetLinkCounts", {}, "https://example.com/")
    assert seen["params"] == {"siteUrl": "https://example.com/", "page": 0}


def test_semrush_never_sends_an_oauth_token_as_an_api_key():
    from app.connectors.authority.providers.backlinks import SemrushProvider

    provider = SemrushProvider()
    assert provider.current_auth_mode() == "api_key"

    class _Ctx:
        access_token = "oauth-token"
        api_key = None

    assert provider._token(_Ctx()) is None


def test_anthropic_fallback_uses_the_anthropic_key():
    import anthropic
    from app.core.inference.llm_client import LLMClient

    captured = {}

    class _Fake:
        def __init__(self, api_key=None, **kw):
            captured["key"] = api_key
            raise RuntimeError("stop")

    client = LLMClient.__new__(LLMClient)
    client.api_key = "primary-groq-key"
    client.timeout = 5
    with patch.object(anthropic, "AsyncAnthropic", _Fake):
        with pytest.raises(RuntimeError):
            asyncio.run(client._generate_anthropic(model="m", system_prompt="", user_prompt="u",
                                                   temperature=0.1, max_tokens=5, api_key="anthropic-key"))
    assert captured["key"] == "anthropic-key"


def test_geo_registry_defaults_are_not_retired_models():
    from app.geo.adapters.registry import build_adapter_with_secret

    with patch.object(settings, "AI_CITATION_CLAUDE_MODEL", None), patch.object(settings, "ANTHROPIC_MODEL", None), \
         patch.object(settings, "AI_CITATION_LLAMA_MODEL", None), patch.object(settings, "GROQ_MODEL", None):
        claude = build_adapter_with_secret("claude", api_key="k")
        groq = build_adapter_with_secret("groq", api_key="k")
    assert claude.model != "claude-3-5-haiku-20241022"
    assert groq.model != "llama-3.3-70b-versatile"


def test_crux_never_borrows_the_gemini_google_api_key(monkeypatch):
    from app.connectors.crux.connector import resolve_crux_api_key

    for name in ("CRUX_API_KEY", "GOOGLE_CRUX_API_KEY", "PAGESPEED_API_KEY", "GOOGLE_PAGESPEED_API_KEY"):
        monkeypatch.setattr(settings, name, None, raising=False)
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(settings, "GOOGLE_API_KEY", "gemini-key", raising=False)
    assert resolve_crux_api_key(None, credential_mode="env") is None


def test_clarity_counts_sessions_from_the_traffic_metric():
    from app.connectors.replay.providers import MicrosoftClarityConnector

    body = [
        {"metricName": "Traffic", "information": [{"totalSessionCount": "120"}, {"totalSessionCount": "30"}]},
        {"metricName": "ScrollDepth", "information": [{"averageScrollDepth": 50}]},
    ]
    summary = MicrosoftClarityConnector(api_token="t").fetch_behavioral_insights(http_get=lambda *a, **k: (200, body))
    assert summary.recorded_sessions == 150


def test_posthog_does_not_treat_a_page_as_a_total():
    from app.connectors.replay.providers import PostHogReplayConnector

    body = {"results": [{"id": 1}, {"id": 2}], "has_next": True}
    conn = PostHogReplayConnector(api_key="phx_x", project_id="1")
    summary = conn.fetch_recordings(total_site_sessions=100, http_get=lambda *a, **k: (200, body))
    assert summary.recorded_sessions is None and summary.consent_recording_coverage_pct is None


def test_local_embedding_failure_never_sends_text_to_a_remote_api(monkeypatch):
    from app.crawl.embeddings import EmbeddingService

    svc = EmbeddingService.__new__(EmbeddingService)
    svc._cache, svc._max_cache_size = {}, 10
    monkeypatch.setattr(settings, "EMBEDDING_PROVIDER", "huggingface")
    monkeypatch.setattr(svc, "_load_local_model", lambda: None, raising=False)
    called = []
    monkeypatch.setattr(svc, "_embed_remote_sync", lambda *_a, **_k: called.append(1) or [[0.1]], raising=False)
    assert svc.embed_documents(["page text"]) == []
    assert svc.embed_query("query") == []
    assert called == []


def test_github_framework_detection_and_no_placeholder_repo():
    from app.connectors.github.client import GitHubClient
    from app.connectors.github.discovery import detect

    assert detect(["next.config.js", "app/layout.tsx"])["framework"] == "Next.js App Router"
    assert detect(["vite.config.ts"])["confidence"] == "MEDIUM"
    assert detect(["README.md"])["framework"] is None
    assert GitHubClient(ConnectorCredentials(provider=ConnectorType.GITHUB)).repo == ""


def test_github_health_reports_real_permissions():
    from app.connectors.github.client import GitHubClient

    fake = _Client([_Resp(200, {"full_name": "o/r", "default_branch": "main", "permissions": {"pull": True, "push": False}})])
    client = GitHubClient(ConnectorCredentials(provider=ConnectorType.GITHUB, repository="o/r", github_token="t"))
    with patch("app.connectors.github.client.httpx.AsyncClient", fake):
        health = asyncio.run(client.test_health())
    assert health.authenticated and health.permissions_granted == ["repo:pull"]


# --- Webhooks ----------------------------------------------------------------------

def test_stripe_signature_verification():
    from app.connectors.webhook_security import verify_stripe_signature

    body = b'{"id":"evt_1"}'
    ts = int(time.time())
    sig = hmac.new(b"whsec", f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    assert verify_stripe_signature("whsec", f"t={ts},v1={sig}", body)
    assert not verify_stripe_signature("whsec", f"t={ts},v1=bad", body)
    assert not verify_stripe_signature("whsec", f"t={ts - 3600},v1={sig}", body)


def test_github_webhook_revokes_uninstalled_app(monkeypatch):
    monkeypatch.setattr(settings, "GITHUB_WEBHOOK_SECRET", "ghsec")
    org = f"org_gh_{uuid.uuid4().hex[:6]}"
    integ = connector_store.add_integration(
        provider=ConnectorType.GITHUB, name="GitHub App", target_url="https://github.com/o",
        credentials=ConnectorCredentials(provider=ConnectorType.GITHUB, extra={"installation_id": "4242"}),
        org_id=org, settings={"auth_mode": "github_app", "installation_id": "4242"},
    )
    try:
        body = json.dumps({"action": "deleted", "installation": {"id": 4242}}).encode()
        client = TestClient(_app())
        bad = client.post("/api/v1/connectors/webhooks/github", content=body, headers={"x-github-event": "installation", "x-hub-signature-256": "sha256=bad"})
        assert bad.status_code == 401
        sig = "sha256=" + hmac.new(b"ghsec", body, hashlib.sha256).hexdigest()
        ok = client.post("/api/v1/connectors/webhooks/github", content=body, headers={"x-github-event": "installation", "x-hub-signature-256": sig})
        assert ok.json()["revoked"] == 1
        from app.connectors.integration_status import compute_status
        from app.connectors.catalog import get_spec
        assert compute_status(get_spec("github"), connector_store.get_integration(integ.integration_id)).value == "REVOKED"
    finally:
        connector_store.delete_integration(integ.integration_id)


# --- GitHub App ---------------------------------------------------------------------

def test_github_app_jwt_is_rs256_signed_with_the_app_key(monkeypatch):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from app.connectors.github import app_auth

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    monkeypatch.setattr(settings, "GITHUB_APP_ID", "12345")
    monkeypatch.setattr(settings, "GITHUB_APP_SLUG", "dristik")
    monkeypatch.setattr(settings, "GITHUB_PRIVATE_KEY", pem.replace("\n", "\\n"))
    token = app_auth.app_jwt(now=1_700_000_000)
    head, payload, sig = token.split(".")
    pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
    claims = json.loads(base64.urlsafe_b64decode(pad(payload)))
    assert claims["iss"] == "12345" and claims["exp"] - claims["iat"] <= 600
    key.public_key().verify(base64.urlsafe_b64decode(pad(sig)), f"{head}.{payload}".encode(), padding.PKCS1v15(), hashes.SHA256())


def test_github_app_start_requires_configuration():
    client = TestClient(_app(), base_url="https://testserver")
    _signup(client)
    with patch.object(settings, "GITHUB_APP_ID", None):
        assert client.get("/api/v1/integrations/github-app/start").status_code == 503


def test_github_app_callback_rejects_a_foreign_session():
    from app.connectors.oauth_providers import _sign

    secret = "test-oauth-state-signing-secret-0123456789abcdef"
    with patch.object(settings, "AUTH_SECRET", secret):
        alpha = TestClient(_app(), base_url="https://testserver")
        a = _signup(alpha)
        beta = TestClient(_app(), base_url="https://testserver")
        _signup(beta)
        state = _sign({"provider": "github_app", "org_id": a["org_id"], "user_id": a["user_id"]})
        res = beta.get(f"/api/v1/integrations/github-app/callback?installation_id=1&state={state}", follow_redirects=False)
    assert res.status_code == 302 and "reason=session" in res.headers["location"]


# --- Commerce & CMS reads ------------------------------------------------------------

def test_woocommerce_orders_are_normalized_and_ssrf_checked():
    from app.connectors import commerce_reads

    with pytest.raises(commerce_reads.ReadError):
        asyncio.run(commerce_reads.woocommerce_orders("https://127.0.0.1", "ck", "cs"))
    with pytest.raises(commerce_reads.ReadError):
        asyncio.run(commerce_reads.woocommerce_orders("http://shop.example.com", "ck", "cs"))

    orders = [{"id": 7, "number": "7", "date_created_gmt": "2026-11-01T00:00:00", "status": "completed",
               "currency": "INR", "total": "1499.00", "refunds": [{"total": "-200.00"}]}]
    fake = _Client([_Resp(200, orders, headers={"x-wp-totalpages": "1"})])
    with patch("app.core.security.ssrf.is_safe_url", lambda url, *a, **k: (True, "")), \
         patch("app.connectors.commerce_reads.httpx.AsyncClient", fake):
        data = asyncio.run(commerce_reads.woocommerce_orders("https://shop.example.com", "ck", "cs"))
    row = data["rows"][0]
    assert (row["total"], row["refunded"], row["currency"]) == (1499.0, 200.0, "INR")
    assert data["complete"] is True and data["classification"] == "OBSERVED_REVENUE"


def test_shopify_orders_missing_amounts_stay_none():
    from app.connectors import commerce_reads

    body = {"data": {"orders": {"edges": [{"node": {"id": "gid://shopify/Order/1", "name": "#1001", "createdAt": "2026-11-01",
            "displayFinancialStatus": "PAID", "cancelledAt": None,
            "totalPriceSet": {"shopMoney": {"amount": "99.50", "currencyCode": "USD"}}, "totalRefundedSet": None}}],
            "pageInfo": {"hasNextPage": True}}}}
    fake = _Client([_Resp(200, body)])
    with patch("app.connectors.commerce_reads.httpx.AsyncClient", fake):
        data = asyncio.run(commerce_reads.shopify_orders("demo.myshopify.com", "shpat_x"))
    row = data["rows"][0]
    assert row["total"] == 99.5 and row["refunded"] is None and data["complete"] is False
    assert fake.calls[0][1].startswith("https://demo.myshopify.com/admin/api/")


def test_data_pull_records_a_sync_and_reaches_operational():
    client = TestClient(_app(), base_url="https://testserver")
    owner = _signup(client)
    integ = connector_store.add_integration(
        provider=ConnectorType.WOOCOMMERCE, name="WooCommerce", target_url="https://shop.example.com",
        credentials=ConnectorCredentials(provider=ConnectorType.WOOCOMMERCE, credential_mode="byok",
                                         extra={"site_url": "https://shop.example.com", "consumer_key": "ck", "consumer_secret": "cs"}),
        org_id=owner["org_id"], settings={"catalog_key": "woocommerce", "credential_mode": "byok"},
    )
    integ.status = ConnectorHealthStatus.CONNECTED
    integ.settings["last_verified_at"] = "2026-11-29T00:00:00+00:00"
    connector_store.persist(integ)

    async def fake_orders(*_a, **_k):
        return {"resource": "orders", "rows": [], "complete": True, "source": "woocommerce_rest_v3"}

    with patch("app.connectors.commerce_reads.woocommerce_orders", fake_orders):
        res = client.get(f"/api/v1/integrations/connections/{integ.integration_id}/data")
    assert res.status_code == 200, res.text
    assert res.json()["connection"]["status"] == "OPERATIONAL"


# --- IndexNow & AI referrals -----------------------------------------------------

def test_indexnow_key_generation_and_honest_submission_state():
    from app.seo import indexnow

    client = TestClient(_app(), base_url="https://testserver")
    _signup(client)
    res = client.post("/api/v1/integrations/indexnow/generate-key", json={"site_url": "example.com"})
    body = res.json()
    assert res.status_code == 200 and len(body["key"]) == 32
    assert body["key_location"] == f"https://example.com/{body['key']}.txt"
    source = open(indexnow.__file__, encoding="utf-8").read()
    assert "accepted for crawling and indexing" not in source


@pytest.mark.parametrize("source,medium,expected", [
    ("chatgpt.com", "referral", "VERIFIED_REFERRAL"),
    ("chatgpt.com", "(none)", "OBSERVED_REFERRAL"),
    ("perplexity.ai", "referral", "VERIFIED_REFERRAL"),
    ("chatgpt_newsletter", "email", "INFERRED"),
    ("google", "organic", "UNKNOWN"),
])
def test_ai_referral_classification(source, medium, expected):
    from app.connectors.google.ai_referrals import classify
    assert classify(source, medium)["classification"] == expected


def test_ai_referral_summary_excludes_unknown_and_states_limitation():
    from app.connectors.google.ai_referrals import summarize

    out = summarize([
        {"source": "chatgpt.com", "medium": "referral", "landing_page": "/a", "sessions": 10.0, "engaged_sessions": 6.0, "key_events": 1.0, "revenue": None},
        {"source": "google", "medium": "organic", "landing_page": "/b", "sessions": 500.0, "engaged_sessions": 1.0, "key_events": 0.0, "revenue": None},
    ])
    assert out["total_ai_sessions"] == 10.0
    assert out["assistants"][0]["assistant"] == "ChatGPT" and out["assistants"][0]["revenue"] is None
    assert "lower bound" in out["limitation"]


# --- Remaining platform-key fallbacks ------------------------------------------------

def test_authority_collection_has_no_platform_key_fallback(monkeypatch):
    from app.connectors.authority.service import get_service
    from app.connectors.authority.registry import get_provider

    monkeypatch.setattr(settings, "AHREFS_API_KEY", "platform-ahrefs")
    svc = get_service()
    ctx = svc._context(f"org_np_{uuid.uuid4().hex[:6]}", get_provider("ahrefs"), "example.com", 28, "standard")
    assert not getattr(ctx, "api_key", None) and not getattr(ctx, "access_token", None)


def test_keyword_gap_without_an_org_never_calls_dataforseo(monkeypatch):
    from app.seo.competitive.keyword_gap import KeywordGapEngine

    monkeypatch.setattr(settings, "DATAFORSEO_LOGIN", "platform")
    monkeypatch.setattr(settings, "DATAFORSEO_PASSWORD", "platform")
    with patch("httpx.post", side_effect=AssertionError("no unbilled platform call")):
        KeywordGapEngine().evaluate_gap("example.com", ["rival.example"])
