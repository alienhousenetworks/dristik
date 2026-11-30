"""
Search-grounding guarantees for the GEO AI citation tracker.

Provider HTTP calls are exercised through httpx.MockTransport so request bodies and
response parsing are checked without live keys.
"""
import json
from typing import Any, Dict, List
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.geo.citations import tracker as tracker_mod
from app.geo.citations.tracker import (
    AiCitationTracker,
    _anthropic_web_search_tool_type,
    _host_matches,
    _wilson_ci,
)


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


# ---------------------------------------------------------------- matching rules

@pytest.mark.parametrize("url,expected", [
    ("https://example.com/pricing", True),
    ("https://www.example.com/", True),
    ("https://blog.example.com/post", True),
    ("example.com", True),
    ("https://example.com.attacker.net/", False),
    ("https://notexample.com/", False),
    ("https://example.co/", False),
    ("not a url", False),
])
def test_host_matching_rejects_lookalikes(url, expected):
    assert _host_matches(url, "www.example.com") is expected


def test_url_only_in_generated_text_is_not_a_citation():
    t = AiCitationTracker()
    res = t._evaluate_engine_output(
        engine_name="X",
        content="Acme (https://acme.io) is a leading option.",
        citations=["https://g2.com/acme-review"],
        target_domain="acme.io",
        brand="Acme",
        search_grounded=True,
    )
    assert res.was_mentioned is True
    assert res.was_cited is False
    assert res.cited_url is None
    assert res.source_domains_used == ["g2.com"]


def test_refusal_repeating_brand_is_not_a_mention():
    t = AiCitationTracker()
    res = t._evaluate_engine_output(
        engine_name="X",
        content="I couldn't find any information about Acme or its pricing.",
        citations=["https://unrelated.org/a"],
        target_domain="acme.io",
        brand="Acme",
        search_grounded=True,
    )
    assert res.was_mentioned is False
    assert res.was_cited is False


def test_regex_evaluation_does_not_claim_accuracy_or_hallucination():
    t = AiCitationTracker()
    res = t._evaluate_engine_output(
        engine_name="X",
        content="1. Rival\n2. Acme is a billing API.",
        citations=["https://rival.com/"],
        target_domain="acme.io",
        brand="Acme",
        search_grounded=True,
    )
    assert res.position == 2
    assert res.has_hallucination is False
    assert res.is_factually_correct is None
    assert res.brand_accuracy == "Unverified"
    assert res.claim_accuracy == "UNVERIFIED"


def test_wilson_interval():
    assert _wilson_ci(0, 0) is None
    lo, hi = _wilson_ci(5, 10)
    assert lo < 50.0 < hi
    assert 0.0 <= lo and hi <= 100.0


def test_anthropic_tool_version_by_model():
    assert _anthropic_web_search_tool_type("claude-haiku-4-5-20251001") == "web_search_20250305"
    assert _anthropic_web_search_tool_type("claude-sonnet-4-6") == "web_search_20260209"
    assert _anthropic_web_search_tool_type("claude-opus-5-5") == "web_search_20260209"


# ---------------------------------------------------------------- provider adapters

@pytest.mark.asyncio
async def test_anthropic_sends_web_search_and_reads_structured_citations():
    seen: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "stop_reason": "end_turn",
            "content": [
                {"type": "server_tool_use", "id": "s1", "name": "web_search", "input": {"query": "acme"}},
                {"type": "web_search_tool_result", "tool_use_id": "s1", "content": [
                    {"type": "web_search_result", "url": "https://acme.io/", "title": "Acme"},
                    {"type": "web_search_result", "url": "https://g2.com/acme", "title": "G2"},
                ]},
                {"type": "text", "text": "Acme is a billing API.", "citations": [
                    {"type": "web_search_result_location", "url": "https://acme.io/", "title": "Acme", "cited_text": "..."},
                ]},
            ],
        })

    async with _client(handler) as c:
        res = await AiCitationTracker()._query_anthropic_live("q", "claude-haiku-4-5-20251001", "sk-ant", c)

    tool = seen["body"]["tools"][0]
    assert tool["name"] == "web_search" and tool["type"].startswith("web_search_")
    assert res["search_grounded"] is True
    assert res["error"] is None
    assert res["citations"] == ["https://acme.io/"]
    assert "https://g2.com/acme" in res["search_results"]


@pytest.mark.asyncio
async def test_anthropic_answer_without_search_is_not_grounded():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": "Acme (https://acme.io) is great."}],
        })

    async with _client(handler) as c:
        res = await AiCitationTracker()._query_anthropic_live("q", "claude-haiku-4-5-20251001", "sk-ant", c)
    assert res["search_grounded"] is False
    assert res["citations"] == []
    assert res["error"]


@pytest.mark.asyncio
async def test_gemini_uses_google_search_and_resolves_redirect_titles():
    seen: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"candidates": [{
            "content": {"parts": [{"text": "Acme leads."}]},
            "groundingMetadata": {"groundingChunks": [
                {"web": {"uri": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc", "title": "acme.io"}},
                {"web": {"uri": "https://g2.com/acme", "title": "G2"}},
            ]},
        }]})

    async with _client(handler) as c:
        res = await AiCitationTracker()._query_gemini_live("q", "google/gemini-2.0-flash", "g-key", c)

    assert seen["body"]["tools"] == [{"google_search": {}}]
    assert "models/gemini-2.0-flash:generateContent" in seen["url"]
    assert res["search_grounded"] is True
    assert res["citations"] == ["https://acme.io", "https://g2.com/acme"]


@pytest.mark.asyncio
async def test_openai_uses_responses_api_web_search():
    seen: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"output": [
            {"type": "web_search_call", "status": "completed",
             "action": {"type": "search", "sources": [{"type": "url", "url": "https://capterra.com/x"}]}},
            {"type": "message", "content": [{"type": "output_text", "text": "Top picks...", "annotations": [
                {"type": "url_citation", "url": "https://acme.io/pricing", "title": "Acme"},
            ]}]},
        ]})

    async with _client(handler) as c:
        res = await AiCitationTracker()._query_openai_responses_live("q", "gpt-4.1-mini", "sk", c)

    assert seen["url"].endswith("/v1/responses")
    assert seen["body"]["tools"] == [{"type": "web_search"}]
    assert res["search_grounded"] is True
    assert res["citations"] == ["https://acme.io/pricing"]
    assert res["search_results"] == ["https://capterra.com/x"]


@pytest.mark.asyncio
async def test_perplexity_reads_citations_without_return_citations_flag():
    seen: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "Acme..."}}],
            "citations": ["https://acme.io/"],
            "search_results": [{"url": "https://acme.io/"}, {"url": "https://g2.com/a"}],
        })

    async with _client(handler) as c:
        res = await AiCitationTracker()._query_perplexity_live("q", "pplx", client=c)

    assert "return_citations" not in seen["body"]
    assert res["search_grounded"] is True
    assert res["citations"] == ["https://acme.io/"]


@pytest.mark.asyncio
async def test_openrouter_never_substitutes_another_model():
    calls: List[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        return httpx.Response(404, text="model not found")

    with patch.dict("os.environ", {"AI_CITATION_WEB_SEARCH": "true"}):
        async with _client(handler) as c:
            res = await AiCitationTracker()._query_openrouter_engine("q", "anthropic/claude-haiku-4.5", "sk-or", c)

    # Exa-first auto mode may retry with the web plugin, but never with a different model.
    assert calls and set(calls) == {"anthropic/claude-haiku-4.5"}
    assert res["error"] and "404" in res["error"]
    assert res["search_grounded"] is False


@pytest.mark.asyncio
async def test_openrouter_web_plugin_requires_structured_annotations():
    seen: Dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Acme is good."}}]})

    with patch.dict("os.environ", {"AI_CITATION_WEB_SEARCH": "true"}):
        async with _client(handler) as c:
            res = await AiCitationTracker()._query_openrouter_engine("q", "qwen/qwen3.8-flash", "sk-or", c)

    assert seen["body"]["plugins"][0]["id"] == "web"
    assert res["search_grounded"] is False
    assert res["error"]


# ---------------------------------------------------------------- dashboard

ENGINES = [
    {"id": "claude", "name": "Claude (Anthropic)", "provider": "anthropic", "api_key": "k", "model": "m", "active": True},
    {"id": "chatgpt", "name": "ChatGPT (OpenAI)", "provider": "openai", "api_key": "k", "model": "m", "active": True},
    {"id": "deepseek", "name": "DeepSeek", "provider": "deepseek", "api_key": "k", "model": "m", "active": True},
    {"id": "qwen", "name": "Qwen (Alibaba)", "provider": "qwen", "api_key": "", "model": "m", "active": False},
]


def _isolated_env(tmp_path):
    return patch.dict("os.environ", {
        "PERPLEXITY_API_KEY": "",
        "AI_CITATION_JUDGE_ENABLED": "false",
        "AI_CITATION_SAMPLES": "1",
        "AI_CITATION_HISTORY_DIR": str(tmp_path),
    })


@pytest.mark.asyncio
async def test_dashboard_separates_discovery_and_branded_and_skips_ungrounded(tmp_path):
    t = AiCitationTracker()
    dispatched: List[str] = []

    async def fake_dispatch(query, eng, client=None):
        dispatched.append(eng["id"])
        if eng["id"] == "claude":
            # Cites the target only on branded queries.
            cites = ["https://acme.io/"] if "Acme" in query else ["https://rival.com/"]
            return {"content": f"Answer about {'Acme' if 'Acme' in query else 'Rival'}.",
                    "citations": cites, "search_results": cites,
                    "search_grounded": True, "error": None, "status_code": 200}
        # ChatGPT answers but returns no search sources -> must not be measured.
        return {"content": "Acme is great.", "citations": [], "search_results": [],
                "search_grounded": False, "error": None, "status_code": 200}

    with _isolated_env(tmp_path), \
         patch.object(tracker_mod.settings, "PERPLEXITY_API_KEY", None), \
         patch.object(tracker_mod, "get_configured_ai_engines", return_value=[dict(e) for e in ENGINES]), \
         patch.object(t, "_dispatch_engine_call", side_effect=fake_dispatch):
        dash = await t.track_buyer_queries(domain="acme.io", biz_name="Acme", niche="billing")

    assert dash.is_live is True
    assert "deepseek" not in dispatched  # no verified search adapter -> not called at all
    assert dash.engines_breakdown["Claude (Anthropic)"] == 40.0  # 2 branded of 5 queries
    assert dash.engines_breakdown["ChatGPT (OpenAI)"] is None
    assert dash.engines_breakdown["DeepSeek"] is None
    assert dash.engines_breakdown["Qwen (Alibaba)"] is None
    assert dash.discovery_citation_rate == 0.0
    assert dash.branded_citation_rate == 100.0
    assert dash.branded_mention_rate == 100.0
    assert dash.search_grounded_engines == ["Claude (Anthropic)"]
    assert "ChatGPT (OpenAI)" in dash.ungrounded_engines and "DeepSeek" in dash.ungrounded_engines
    assert dash.citation_rate_ci is not None
    assert {q.query_type for q in dash.tracked_queries} == {"discovery", "branded_accuracy"}
    assert sum(q.query_type == "discovery" for q in dash.tracked_queries) == 3
    chatgpt_rows = [e for q in dash.tracked_queries for e in q.engines if e.engine == "ChatGPT (OpenAI)"]
    assert all(r.extractability_health == "UNAVAILABLE" and not r.was_mentioned for r in chatgpt_rows)


@pytest.mark.asyncio
async def test_dashboard_fails_closed_when_no_engine_can_search(tmp_path):
    t = AiCitationTracker()
    engines = [{"id": "deepseek", "name": "DeepSeek", "provider": "deepseek", "api_key": "k", "model": "m", "active": True}]
    with _isolated_env(tmp_path), \
         patch.object(tracker_mod.settings, "PERPLEXITY_API_KEY", None), \
         patch.object(tracker_mod, "get_configured_ai_engines", return_value=engines), \
         patch.object(t, "_dispatch_engine_call", new_callable=AsyncMock) as dispatch:
        dash = await t.track_buyer_queries(domain="acme.io", biz_name="Acme", niche="billing")

    assert dash.is_live is False
    assert dash.failure_code == "no_search_grounded_engine"
    assert dash.overall_ai_citation_score is None
    assert not dispatch.called


@pytest.mark.asyncio
async def test_slow_engine_times_out_without_discarding_other_engines(tmp_path):
    import asyncio as _asyncio
    t = AiCitationTracker()

    async def fake_dispatch(query, eng, client=None):
        if eng["id"] == "chatgpt":
            await _asyncio.sleep(5)  # far beyond the per-engine limit below
        cites = ["https://acme.io/"]
        return {"content": "Acme answer.", "citations": cites, "search_results": cites,
                "search_grounded": True, "error": None, "status_code": 200}

    engines = [dict(e) for e in ENGINES[:2]]
    with _isolated_env(tmp_path), \
         patch.object(tracker_mod, "ENGINE_CALL_TIMEOUT_SECONDS", 0.2), \
         patch.object(tracker_mod.settings, "PERPLEXITY_API_KEY", None), \
         patch.object(tracker_mod, "get_configured_ai_engines", return_value=engines), \
         patch.object(t, "_dispatch_engine_call", side_effect=fake_dispatch):
        dash = await t.track_buyer_queries(domain="acme.io", biz_name="Acme", niche="billing")

    assert dash.is_live is True
    assert dash.engines_breakdown["Claude (Anthropic)"] == 100.0
    assert dash.engines_breakdown["ChatGPT (OpenAI)"] is None
    assert any("did not answer within" in e for e in dash.engine_errors)


def test_empty_answer_with_sources_is_not_counted():
    res = AiCitationTracker._result("", ["https://acme.io/"])
    assert res["search_grounded"] is False and res["error"]


def test_reasoning_cap_setting_parses_per_model():
    from app.geo.citations.tracker import reasoning_cap_for
    with patch.dict("os.environ", {"AI_CITATION_REASONING_CAPS": "qwen/qwen3.8-flash=400, other/m=800"}):
        assert reasoning_cap_for("qwen/qwen3.8-flash") == 400
        assert reasoning_cap_for("other/m") == 800
        assert reasoning_cap_for("anthropic/claude-haiku-4.5") is None
    with patch.dict("os.environ", {"AI_CITATION_REASONING_CAPS": ""}):
        assert reasoning_cap_for("qwen/qwen3.8-flash") is None
