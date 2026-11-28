import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.connectors.authority.providers.gsc import _select_site
from app.connectors.authority.providers.ga4 import _select_property
from app.connectors.authority.providers.bing import _match
from app.connectors.authority.models import ExternalProperty
from app.connectors.crux.connector import CruxConnector
from app.connectors.base.models import ConnectorCredentials, ConnectorType
from app.core.config import settings
from app.seo.indexnow import IndexNowClient, IndexNowState
from app.geo.attribution import (
    AttributionStatus,
    classify_ai_referral,
    analyze_ai_referrals,
)


def test_gsc_site_selection_with_various_url_formats():
    properties = [
        ExternalProperty(
            property_id="sc-domain:example.com",
            provider="google_search_console",
            external_property_id="sc-domain:example.com",
            label="sc-domain:example.com",
            domain="example.com",
        ),
        ExternalProperty(
            property_id="https://sub.example.com/",
            provider="google_search_console",
            external_property_id="https://sub.example.com/",
            label="https://sub.example.com/",
            domain="sub.example.com",
        ),
    ]

    # Test full https URL matching
    assert _select_site(properties, "https://example.com/", None) == "sc-domain:example.com"
    assert _select_site(properties, "https://example.com", None) == "sc-domain:example.com"
    assert _select_site(properties, "example.com", None) == "sc-domain:example.com"
    assert _select_site(properties, "www.example.com", None) == "sc-domain:example.com"
    assert _select_site(properties, "https://www.example.com/", None) == "sc-domain:example.com"

    # Test subdomain matching
    assert _select_site(properties, "https://sub.example.com/", None) == "https://sub.example.com/"
    assert _select_site(properties, "sub.example.com", None) == "https://sub.example.com/"


def test_ga4_property_selection():
    properties = [
        ExternalProperty(
            property_id="properties/123456",
            provider="google_analytics_4",
            external_property_id="properties/123456",
            label="Example Production",
            domain="example.com",
        ),
        ExternalProperty(
            property_id="properties/789012",
            provider="google_analytics_4",
            external_property_id="properties/789012",
            label="Other Brand",
            domain="other.com",
        ),
    ]

    # Matches by domain even when domain includes protocol
    assert _select_property(properties, None, "https://example.com/") == "properties/123456"
    assert _select_property(properties, None, "http://www.example.com") == "properties/123456"
    assert _select_property(properties, None, "example.com") == "properties/123456"


def test_bing_webmaster_matching():
    properties = [
        ExternalProperty(
            property_id="https://example.com/",
            provider="bing_webmaster",
            external_property_id="https://example.com/",
            label="https://example.com/",
            domain="https://example.com/",
        ),
    ]

    assert _match(properties, "https://example.com/") == "https://example.com/"
    assert _match(properties, "example.com") == "https://example.com/"
    assert _match(properties, "https://www.example.com/") == "https://example.com/"


@pytest.mark.asyncio
async def test_crux_connector_origin_normalization():
    conn = CruxConnector(ConnectorCredentials(provider=ConnectorType.CRUX, api_key="test-api-key"))

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "record": {
            "metrics": {
                "largest_contentful_paint": {"percentiles": {"p75": 1800}},
                "interaction_to_next_paint": {"percentiles": {"p75": 120}},
                "cumulative_layout_shift": {"percentiles": {"p75": 0.04}},
            }
        }
    }

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_resp
        telemetry = await conn.fetch_telemetry("https://example.com/")

        # Verify origin was sanitized to prevent https://https://
        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args.kwargs
        assert call_kwargs["json"]["origin"] == "https://example.com"
        assert telemetry.metrics["p75_lcp_ms"] == 1800.0


def test_sso_redirect_uri_resolution():
    with patch.object(settings, "GOOGLE_OAUTH_REDIRECT_URI", "https://custom.domain.com/callback"):
        assert settings.registered_google_redirect_uri() == "https://custom.domain.com/callback"
        assert settings.external_oauth_redirect_uri() == "https://custom.domain.com/callback"


@pytest.mark.asyncio
async def test_indexnow_client_key_verification_and_submission():
    client = IndexNowClient(key="mock-indexnow-key")

    # Test key verification
    mock_get = MagicMock()
    mock_get.status_code = 200
    mock_get.text = "mock-indexnow-key\n"

    with patch("httpx.AsyncClient.get", new_callable=AsyncMock) as mock_client_get:
        mock_client_get.return_value = mock_get
        verified, msg = await client.verify_key_location("https://example.com/")
        assert verified is True
        assert "Key verified successfully" in msg

    # Test URL submission
    mock_post = MagicMock()
    mock_post.status_code = 200
    mock_post.text = "OK"

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_client_post:
        mock_client_post.return_value = mock_post
        result = await client.submit_urls(
            host="example.com",
            urls=["https://example.com/page1", "https://example.com/page2"],
        )
        assert result["status"] == IndexNowState.SUBMISSION_ACCEPTED.value
        assert result["accepted"] is True
        assert result["submitted_count"] == 2


def test_ai_referral_attribution_classification():
    # 1. ChatGPT referrer
    platform, status, conf = classify_ai_referral(
        http_referrer="https://chatgpt.com/",
        landing_page="https://example.com/product",
    )
    assert platform == "ChatGPT"
    assert status == AttributionStatus.OBSERVED_REFERRAL
    assert conf >= 0.9

    # 2. Perplexity referrer
    platform, status, conf = classify_ai_referral(
        http_referrer="https://www.perplexity.ai/search",
        landing_page="https://example.com/",
    )
    assert platform == "Perplexity"
    assert status == AttributionStatus.OBSERVED_REFERRAL

    # 3. Claude UTM campaign
    platform, status, conf = classify_ai_referral(
        utm_source="claude",
        utm_medium="ai_referral",
        landing_page="https://example.com/",
    )
    assert platform == "Claude"
    assert status == AttributionStatus.OBSERVED_REFERRAL

    # 4. Verified signed token referral
    platform, status, conf = classify_ai_referral(
        http_referrer="https://gemini.google.com/",
        is_signed_token=True,
    )
    assert platform == "Gemini"
    assert status == AttributionStatus.VERIFIED_REFERRAL
    assert conf == 1.0

    # 5. Non-AI referrer
    platform, status, conf = classify_ai_referral(
        http_referrer="https://facebook.com/",
        landing_page="https://example.com/",
    )
    assert platform is None
    assert status == AttributionStatus.DIRECT_OR_UNKNOWN


def test_ai_referral_summary_aggregation():
    sessions = [
        {"referrer": "https://chatgpt.com/", "landing_page": "https://example.com/a"},
        {"referrer": "https://perplexity.ai/", "landing_page": "https://example.com/b"},
        {"utm_source": "claude", "utm_medium": "ai", "landing_page": "https://example.com/c"},
        {"referrer": "https://google.com/", "landing_page": "https://example.com/d"},
    ]

    summary = analyze_ai_referrals(sessions, domain="example.com")
    assert summary.total_sessions_analyzed == 4
    assert summary.ai_referral_sessions_count == 3
    assert summary.by_platform.get("ChatGPT") == 1
    assert summary.by_platform.get("Perplexity") == 1
    assert summary.by_platform.get("Claude") == 1
