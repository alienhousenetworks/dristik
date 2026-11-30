import pytest
from unittest.mock import AsyncMock, patch

from app.core.config import Settings
from app.core.inference.budget_manager import BudgetManager
from app.geo.citations.tracker import AiCitationTracker


def test_openrouter_tiered_defaults_use_luna_and_sonnet():
    s = Settings(
        LLM_PROVIDER="openrouter",
        OPENROUTER_API_KEY="sk-or-test",
        OPENROUTER_MODEL=None,
        OPENROUTER_MODEL_FAST=None,
        OPENROUTER_MODEL_REASONING=None,
        LLM_MODEL=None,
        LLM_MODEL_FAST=None,
        LLM_MODEL_REASONING=None,
    )
    creds = s.get_llm_credentials(provider_override="openrouter")
    assert creds["model_fast"] == "openai/gpt-6-luna"
    assert creds["model_reasoning"] == "anthropic/claude-sonnet-5.5"


def test_enterprise_budget_manager_does_not_truncate_at_350_calls():
    plan = BudgetManager.compute_audit_budget(pages_count=10, tier_id="enterprise")
    assert plan.max_model_calls >= 550


@pytest.mark.asyncio
async def test_openrouter_citation_search_auto_prefers_exa_and_falls_back_to_web(monkeypatch):
    tracker = AiCitationTracker()

    # 1. Exa succeeds -> returns exa without calling web plugin
    monkeypatch.setenv("AI_CITATION_OPENROUTER_SEARCH_MODE", "auto")
    with patch.object(
        tracker,
        "_query_openai_compatible_engine",
        new=AsyncMock(return_value={"text": "ok", "search_grounded": True, "error": None}),
    ) as mock_call:
        res = await tracker._query_openrouter_engine("best seo tool", "openai/gpt-6-luna", "sk-or-test")
        assert res["search_mode_used"] == "exa"
        assert mock_call.call_count == 1
        assert mock_call.call_args.kwargs["extra_body"]["plugins"][0]["engine"] == "exa"

    # 2. Exa fails/ungrounded -> auto falls back to web plugin
    with patch.object(
        tracker,
        "_query_openai_compatible_engine",
        new=AsyncMock(
            side_effect=[
                {"text": "", "search_grounded": False, "error": "exa failed"},
                {"text": "ok", "search_grounded": True, "error": None},
            ]
        ),
    ) as mock_call:
        res = await tracker._query_openrouter_engine("best seo tool", "openai/gpt-6-luna", "sk-or-test")
        assert res["search_mode_used"] == "web_plugin_fallback"
        assert mock_call.call_count == 2
        assert "engine" not in mock_call.call_args_list[1].kwargs["extra_body"]["plugins"][0]
