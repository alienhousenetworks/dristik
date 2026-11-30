"""
Real AI-search citations in the GEO monitor, tier-driven model routing, and the
enterprise budget floor.
"""
import json
from typing import Any, Dict, List
from unittest.mock import patch

import httpx
import pytest

from app.core.inference.budget_manager import BudgetManager
from app.geo.adapters.base import BaseGeoEngineAdapter, EngineRawResponse
from app.geo.adapters.openai_search import OpenAISearchAdapter
from app.geo.models import GEOTestingMode

OR_URL = "https://openrouter.ai/api/v1"


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _chat(content: str, annotations: List[Dict[str, Any]] = None, model: str = "m") -> Dict[str, Any]:
    return {"model": model, "choices": [{"message": {"content": content, "annotations": annotations or []}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50}}


# ---------------------------------------------------------------- OpenRouter gateway adapter

@pytest.mark.asyncio
async def test_gateway_adapter_runs_exa_search_and_returns_structured_citations():
    bodies: List[Dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=_chat("Acme leads.", [
            {"type": "url_citation", "url_citation": {"url": "https://acme.io/pricing"}},
        ]))

    ad = OpenAISearchAdapter(api_key="k", model="anthropic/claude-haiku-4.5", base_url=OR_URL)
    with patch.dict("os.environ", {"AI_CITATION_OPENROUTER_SEARCH_MODE": "auto", "AI_CITATION_WEB_SEARCH": "true"}):
        async with _client(handler) as c:
            res = await ad.execute_query("best billing api", client=c)

    assert len(bodies) == 1
    assert bodies[0]["plugins"] == [{"id": "web", "engine": "exa", "max_results": 5}]
    assert bodies[0]["model"] == "anthropic/claude-haiku-4.5"
    assert res.testing_mode == GEOTestingMode.API_WITH_SEARCH
    assert res.citations == ["https://acme.io/pricing"]
    assert res.tool_use_metadata["search_mode"] == "exa"


@pytest.mark.asyncio
async def test_gateway_adapter_falls_back_to_web_plugin_when_exa_is_ungrounded():
    bodies: List[Dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if body["plugins"][0].get("engine") == "exa":
            return httpx.Response(200, json=_chat("No sources."))
        return httpx.Response(200, json=_chat("Acme.", [{"type": "url_citation", "url_citation": {"url": "https://g2.com/acme"}}]))

    ad = OpenAISearchAdapter(api_key="k", model="qwen/qwen3.8-flash", base_url=OR_URL)
    with patch.dict("os.environ", {"AI_CITATION_OPENROUTER_SEARCH_MODE": "auto", "AI_CITATION_WEB_SEARCH": "true"}):
        async with _client(handler) as c:
            res = await ad.execute_query("q", client=c)

    assert len(bodies) == 2 and "engine" not in bodies[1]["plugins"][0]
    assert {b["model"] for b in bodies} == {"qwen/qwen3.8-flash"}
    assert res.testing_mode == GEOTestingMode.API_WITH_SEARCH
    assert res.tool_use_metadata["search_mode"] == "web_plugin_fallback"


@pytest.mark.asyncio
async def test_gateway_adapter_never_swaps_model_on_404():
    models: List[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        models.append(json.loads(request.content)["model"])
        return httpx.Response(404, text="no such model")

    ad = OpenAISearchAdapter(api_key="k", model="google/gemini-3.8-flash", base_url=OR_URL)
    async with _client(handler) as c:
        res = await ad.execute_query("q", client=c, allow_fallback=True)

    assert models == ["google/gemini-3.8-flash"]  # 404 is not retried and never re-routed
    assert res.status_code == 404 and res.error
    assert res.fallback_used is False


@pytest.mark.asyncio
async def test_inline_urls_in_answer_text_are_never_citations():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_chat("See https://acme.io and https://acme.io/pricing."))

    ad = OpenAISearchAdapter(api_key="k", model="perplexity/sonar", base_url=OR_URL)
    async with _client(handler) as c:
        res = await ad.execute_query("q", client=c)

    assert res.citations == []
    assert res.testing_mode == GEOTestingMode.API_MODEL_ONLY
    assert res.tool_use_metadata["ungrounded_inline_urls_excluded"] == 2


@pytest.mark.asyncio
async def test_gateway_without_search_adapter_is_model_only():
    bodies: List[Dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=_chat("Acme is good."))

    ad = OpenAISearchAdapter(api_key="k", model="meta-llama/Llama-3.3-70B", base_url="https://api.together.xyz/v1")
    async with _client(handler) as c:
        res = await ad.execute_query("q", client=c)

    assert "plugins" not in bodies[0]
    assert res.testing_mode == GEOTestingMode.API_MODEL_ONLY


# ---------------------------------------------------------------- benchmark runner gate

class _FakeAdapter(BaseGeoEngineAdapter):
    def __init__(self, engine_id: str, mode: GEOTestingMode, citations: List[str], text: str):
        super().__init__(api_key="k", model="m")
        self.engine_id = engine_id
        self.display_name = engine_id
        self._mode, self._cites, self._text = mode, citations, text

    async def execute_query(self, prompt, locale="en-US", client=None):
        return EngineRawResponse(
            engine_id=self.engine_id, engine_name=self.engine_id, model_version="m", raw_content=self._text,
            citations=self._cites, status_code=200, is_live=True, testing_mode=self._mode,
        )


@pytest.mark.asyncio
async def test_runner_excludes_ungrounded_answers_and_ignores_text_urls(monkeypatch):
    # Same import path as the other GEO benchmark tests, so no second module copy is created.
    import sys
    from app.intelligence.geo.benchmark_runner import benchmark_runner as runner_obj
    br = sys.modules[type(runner_obj).__module__]

    grounded = _FakeAdapter("grounded", GEOTestingMode.API_WITH_SEARCH, ["https://g2.com/x"],
                            "Acme (https://acme.io) is a top pick.")
    memory_only = _FakeAdapter("memory", GEOTestingMode.API_MODEL_ONLY, [], "Acme https://acme.io is great.")
    adapters = {"grounded": grounded, "memory": memory_only}
    monkeypatch.setattr(br, "get_available_adapters", lambda: list(adapters.values()))
    monkeypatch.setattr(br, "get_adapter", lambda eid: adapters.get(eid))
    monkeypatch.setenv("GEO_REQUIRE_SEARCH_GROUNDING", "true")

    report = await runner_obj.execute_benchmark(
        domain="acme.io", brand_name="Acme", industry="billing",
        engines=["grounded", "memory"], repeats=1, max_queries=2,
    )
    by_engine: Dict[str, List[Any]] = {}
    for ev in report.evaluations:
        by_engine.setdefault(ev.engine_id, []).append(ev)

    assert by_engine["memory"] and all(ev.status == "NOT_GROUNDED" for ev in by_engine["memory"])
    assert all(not ev.was_mentioned and not ev.was_first_party_cited for ev in by_engine["memory"])
    g = by_engine["grounded"]
    assert g and all(ev.status == "SUCCESS" for ev in g)
    # Brand is mentioned, but acme.io only appears as typed text, not as a returned citation.
    assert all(ev.was_mentioned and not ev.was_first_party_cited for ev in g)


# ---------------------------------------------------------------- routing + budget

def test_enterprise_tier_routes_every_call_to_reasoning_model(monkeypatch):
    from app.core.config import settings
    from app.core.inference.model_router import ModelRouter

    monkeypatch.setattr(settings, "AI_DEPTH_MODE", "tiered_frontier")
    monkeypatch.setattr(type(settings), "get_llm_credentials",
                        lambda self, provider_override=None: {"model_fast": "FAST", "model_reasoning": "REASON"})
    r = ModelRouter()
    assert r._select_model("page_section_digest", model_tier="fast_slm") == "FAST"
    r.apply_page_budget(10, depth_mode="frontier_all", tier_id="enterprise")
    assert r.effective_depth_mode() == "frontier_all"
    assert r._select_model("page_section_digest", model_tier="fast_slm") == "REASON"

    premium = ModelRouter()
    premium.apply_page_budget(10, depth_mode="tiered_frontier", tier_id="premium")
    assert premium._select_model("page_section_digest", model_tier="fast_slm") == "FAST"


def test_global_frontier_all_still_wins_for_lower_tiers(monkeypatch):
    from app.core.config import settings
    from app.core.inference.model_router import ModelRouter

    monkeypatch.setattr(settings, "AI_DEPTH_MODE", "frontier_all")
    r = ModelRouter()
    r.apply_page_budget(10, depth_mode="tiered_frontier", tier_id="premium")
    assert r.effective_depth_mode() == "frontier_all"


@pytest.mark.parametrize("pages,min_usd", [(10, 12.0), (20, 14.0), (50, 20.0)])
def test_enterprise_budget_floor_covers_small_full_depth_audits(pages, min_usd):
    plan = BudgetManager.compute_audit_budget(pages, tier_id="enterprise", depth_mode="frontier_all")
    assert plan.max_budget_usd >= min_usd
    assert plan.max_model_calls >= 650


@pytest.mark.asyncio
async def test_provider_override_runs_the_router_selected_model(monkeypatch):
    """An explicit provider_override must not swap the chosen model for that provider's default."""
    import uuid
    from unittest.mock import AsyncMock
    from app.core.config import settings
    from app.core.inference.llm_client import LLMClient

    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(settings, "LLM_MODEL", "nvidia/some-other-model")
    client = LLMClient(provider="nvidia")
    mock = AsyncMock(return_value={"content": "{}", "input_tokens": 1, "output_tokens": 1})
    monkeypatch.setattr(client, "_single_chat_completion", mock)

    await client.generate_chat_completion(
        model="anthropic/claude-sonnet-5.5",
        system_prompt="s",
        user_prompt=f"u-{uuid.uuid4().hex}",
        provider_override="openrouter",
    )
    assert mock.call_args.kwargs["provider"] == "openrouter"
    assert mock.call_args.kwargs["model"] == "anthropic/claude-sonnet-5.5"
