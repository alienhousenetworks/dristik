"""
Unit and integration tests for DataForSEO integrations:
- Connector health checks (appendix/user_data)
- Keywords Data provider (search volume & CPC)
- Backlinks profile summary
- Competitor keyword gap / domain intersection
- AI Optimization GEO adapter
- Strict zero-fake fallback validation when unconfigured
"""
import pytest
from unittest.mock import patch, MagicMock
import httpx

from app.domain.enums import MetricProvenanceState, ConnectorHealthStatus
from app.connectors.dataforseo.connector import DataForSeoConnector
from app.connectors.dataforseo.dataforseo_provider import KeywordAndBacklinkProvider
from app.geo.adapters.dataforseo import DataForSeoAiAdapter
from app.geo.adapters.registry import get_adapter, build_adapter_with_secret
from app.seo.competitive.keyword_gap import KeywordGapEngine


@pytest.mark.asyncio
async def test_connector_health_unconfigured():
    connector = DataForSeoConnector(credentials=MagicMock(username="", app_password="", api_key=""))
    with patch("app.connectors.dataforseo.connector.settings") as mock_settings:
        mock_settings.DATAFORSEO_LOGIN = ""
        mock_settings.DATAFORSEO_PASSWORD = ""
        health = await connector.test_connection()
        assert health.status == ConnectorHealthStatus.UNAUTHORIZED
        assert not health.authenticated


@pytest.mark.asyncio
async def test_connector_health_valid_mock():
    connector = DataForSeoConnector(credentials=MagicMock(username="test_login", app_password="test_password", api_key=None))
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "tasks": [{"result": [{"money": 45.50}]}]
    }

    with patch("httpx.AsyncClient.get", return_value=mock_resp):
        health = await connector.test_connection()
        assert health.status == ConnectorHealthStatus.CONNECTED
        assert health.authenticated
        assert "45.50" in health.message


@pytest.mark.asyncio
async def test_connector_health_user_data_money_balance():
    connector = DataForSeoConnector(credentials=MagicMock(username="test_login", app_password="test_password", api_key=None))
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "version": "0.1.2026",
        "status_code": 20000,
        "status_message": "Ok.",
        "tasks": [
            {
                "id": "dfs_task_123",
                "status_code": 20000,
                "result": [
                    {
                        "login": "test_user@example.com",
                        "money_balance": 120.75,
                    }
                ],
            }
        ],
    }

    with patch("httpx.AsyncClient.get") as mock_get:
        mock_get.return_value = mock_resp
        health = await connector.test_connection()
        assert health.status == ConnectorHealthStatus.CONNECTED
        assert health.authenticated
        assert "120.75" in health.message
        # Verify it called the correct endpoint
        called_url = mock_get.call_args[0][0]
        assert called_url == "https://api.dataforseo.com/v3/appendix/user_data"


@pytest.mark.asyncio
async def test_connector_health_api_error_response():
    connector = DataForSeoConnector(credentials=MagicMock(username="test_login", app_password="wrong_password", api_key=None))
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "version": "0.1.2026",
        "status_code": 40100,
        "status_message": "Invalid API credentials.",
        "tasks": [],
    }

    with patch("httpx.AsyncClient.get", return_value=mock_resp):
        health = await connector.test_connection()
        assert health.status == ConnectorHealthStatus.DISCONNECTED
        assert not health.authenticated
        assert "Invalid API credentials" in health.message


def test_keyword_provider_unconfigured_safeguard():
    provider = KeywordAndBacklinkProvider(login=None, password=None)
    assert not provider.is_connected
    res = provider.fetch_keywords("example.com")
    assert res.provenance == MetricProvenanceState.NOT_CONNECTED
    assert len(res.keywords) == 0
    assert "Configure DATAFORSEO_LOGIN" in res.status_notice

    bl = provider.fetch_backlink_profile("example.com")
    assert bl.provenance == MetricProvenanceState.NOT_CONNECTED
    assert bl.total_backlinks is None
    assert bl.referring_domains is None


def test_keyword_provider_measured_mock():
    provider = KeywordAndBacklinkProvider(login="test_login", password="test_password")
    assert provider.is_connected

    mock_task = {
        "status_code": 20000,
        "result": [
            {
                "keyword": "seo audit tool",
                "search_volume": 4400,
                "cpc": 3.75,
                "competition_index": 45,
                "keyword_difficulty": 52,
                "serp_features": ["ai_overview", "featured_snippet"],
            }
        ]
    }

    with patch.object(provider, "_post", return_value=mock_task):
        res = provider.fetch_keywords("dristik.ai", seed_keywords=["seo audit tool"])
        assert res.provenance == MetricProvenanceState.MEASURED
        assert len(res.keywords) == 1
        kw = res.keywords[0]
        assert kw.keyword == "seo audit tool"
        assert kw.search_volume == 4400
        assert kw.cpc_usd == 3.75
        assert kw.competition == 0.45
        assert kw.keyword_difficulty == 52
        assert "ai_overview" in kw.serp_features


def test_keyword_gap_domain_intersection_mock():
    engine = KeywordGapEngine()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "tasks": [
            {
                "result": [
                    {
                        "keyword_data": {
                            "keyword": "automated core web vitals",
                            "keyword_info": {"search_volume": 1200, "cpc": 2.50},
                            "keyword_properties": {"keyword_difficulty": 38},
                        },
                        "first_domain_serp_element": {"rank_group": 3},
                    }
                ]
            }
        ]
    }

    # Live calls need an organization to bill and its own DataForSEO credentials.
    with patch("httpx.post", return_value=mock_response), \
         patch("app.connectors.dataforseo.dataforseo_provider.resolve_dataforseo_credentials",
               return_value=("org-login", "org-password", "byok")):
        items = engine._query_dataforseo_domain_intersection("dristik.ai", "competitor.com", "org_gap_test")
        assert len(items) == 1
        assert items[0].keyword == "automated core web vitals"
        assert items[0].search_volume == 1200
        assert items[0].competitor_rank == 3
        assert items[0].gap_type == "MISSING_OPPORTUNITY"
        assert items[0].estimated_monthly_visits_opportunity > 0
        # Without an organization nothing is called and nothing is returned.
        assert engine._query_dataforseo_domain_intersection("dristik.ai", "competitor.com") == []


@pytest.mark.asyncio
async def test_ai_optimization_adapter_unconfigured():
    adapter = DataForSeoAiAdapter(login="", password="")
    assert not adapter.is_configured()
    res = await adapter.execute_query(prompt="Analyze this site")
    assert not res.is_live
    assert res.status_code == 401
    assert "credentials not configured" in (res.error or "")


@pytest.mark.asyncio
async def test_ai_optimization_adapter_measured_mock():
    adapter = DataForSeoAiAdapter(login="test_user", password="test_password", model="chatgpt")
    assert adapter.is_configured()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "tasks": [
            {
                "id": "dfs_task_123",
                "status_code": 20000,
                "cost": 0.002,
                "result": [
                    {
                        "text": "Dristik AI is an enterprise search and GEO optimization platform.",
                        "items": [
                            {"type": "citation", "url": "https://dristik.ai/features", "title": "Dristik Features"},
                            {"type": "citation", "url": "https://chatgpt.com/junk", "title": "Internal Link"},
                        ],
                    }
                ],
            }
        ]
    }

    with patch("httpx.AsyncClient.post", return_value=mock_resp):
        res = await adapter.execute_query(prompt="What is Dristik AI?")
        assert res.is_live
        assert res.status_code == 200
        assert "Dristik AI is an enterprise search" in res.raw_content
        # Note: https://chatgpt.com/junk must be filtered out by filter_third_party_citations
        assert "https://dristik.ai/features" in res.citations
        assert not any("chatgpt.com" in c for c in res.citations)


def test_registry_integration():
    adapter = get_adapter("dataforseo_ai")
    assert adapter is not None
    assert adapter.engine_id == "dataforseo_ai"

    built = build_adapter_with_secret("dataforseo_ai", api_key="my_login", endpoint_url="my_password")
    assert built is not None
    assert built.is_configured()
    assert built.engine_id == "dataforseo_ai"


def test_geo_routing_provider_env_selection(monkeypatch):
    # 1. When mode is "direct", chatgpt always resolves to OpenAISearchAdapter
    monkeypatch.setenv("GEO_AI_ROUTING_PROVIDER", "direct")
    monkeypatch.setenv("DATAFORSEO_LOGIN", "login_test")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "pwd_test")
    ad_direct = get_adapter("chatgpt")
    assert ad_direct.__class__.__name__ == "OpenAISearchAdapter"

    # 2. When mode is "dataforseo", chatgpt routes via DataForSeoAiAdapter
    monkeypatch.setenv("GEO_AI_ROUTING_PROVIDER", "dataforseo")
    ad_dfs = get_adapter("chatgpt")
    assert ad_dfs.__class__.__name__ == "DataForSeoAiAdapter"
    assert ad_dfs.model == "chatgpt"

    # 3. When mode is "auto" and direct key is missing, auto-fallback to DataForSEO
    monkeypatch.setenv("GEO_AI_ROUTING_PROVIDER", "auto")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("AI_CITATION_CHATGPT_API_KEY", raising=False)
    ad_auto = get_adapter("chatgpt")
    assert ad_auto.__class__.__name__ == "DataForSeoAiAdapter"

    # 4. When mode is "auto" and direct key IS present, direct adapter is preferred
    monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-test-direct-key")
    ad_auto_direct = get_adapter("chatgpt")
    assert ad_auto_direct.__class__.__name__ == "OpenAISearchAdapter"


@pytest.mark.asyncio
async def test_dataforseo_connector_env_vs_byok_mode_selection(monkeypatch):
    from app.connectors.base.models import ConnectorCredentials
    from app.domain.enums import ConnectorType

    monkeypatch.setenv("DATAFORSEO_LOGIN", "env_user@company.com")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "env_secret_pass")

    # 1. Explicit BYOK mode with empty user credentials must NOT silently fall back to .env
    byok_empty = DataForSeoConnector(
        ConnectorCredentials(provider=ConnectorType.DATAFORSEO, credential_mode="byok")
    )
    health_byok_empty = await byok_empty.test_connection()
    assert not health_byok_empty.authenticated
    assert health_byok_empty.credential_source == "byok"

    # 2. Explicit ENV mode uses server .env credentials even when no username/password are on credentials object
    env_conn = DataForSeoConnector(
        ConnectorCredentials(provider=ConnectorType.DATAFORSEO, credential_mode="env")
    )
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"tasks": [{"result": [{"money": 99.00}]}]}
    with patch("httpx.AsyncClient.get", return_value=mock_resp):
        health_env = await env_conn.test_connection()
        assert health_env.authenticated
        assert health_env.credential_source == "env"
        assert "Server .env" in health_env.message


