"""
Completion checks for the cost-optimisation plan: router strict output, two-point prompt caching,
critic number check, cache pricing, shared discovery cache (SQLite + wiring), evidence ranking,
template copywriting and report batches.
"""
import asyncio
import json
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import AsyncMock

import pytest

from app.core.config import settings


# ---------------------------------------------------------------- 1. router strict output

def _router_with(monkeypatch, reply: Dict[str, Any]):
    from app.core.inference.model_router import ModelRouter

    monkeypatch.setattr(type(settings), "get_llm_credentials",
                        lambda self, **kw: {"api_key": "k", "model_fast": "m", "model_reasoning": "m"})
    router = ModelRouter()
    client = AsyncMock()
    client.provider = "openrouter"
    client.generate_chat_completion.return_value = {"content": json.dumps(reply), "input_tokens": 10, "output_tokens": 5}
    router.client = client
    return router, client


def test_router_strict_schema_is_sent_and_string_fields_are_restored(monkeypatch):
    from app.core.inference.schemas.strict_outputs import SPECIALIST_STRICT_SCHEMA

    monkeypatch.setattr(settings, "LLM_STRICT_SCHEMA", True)
    reply = {"status": "completed", "unavailable_reason": None, "mode": "OBSERVED", "claims": [],
             "tool_calls": [{"tool": "get_page", "args_json": "{\"url\": \"https://a.io\"}"}],
             "observations_json": "{\"pages\": 3}"}
    router, client = _router_with(monkeypatch, reply)
    out = asyncio.run(router.generate_structured(
        capability="seo_verification", agent_role="SEO", task_contract="t", json_schema=SPECIALIST_STRICT_SCHEMA))
    kw = client.generate_chat_completion.call_args.kwargs
    assert kw["json_schema"] == SPECIALIST_STRICT_SCHEMA
    assert "args_json" in kw["user_prompt"]  # strict-format note added to the prompt
    assert out["tool_calls"][0]["args"] == {"url": "https://a.io"}
    assert out["observations"] == {"pages": 3}


def test_router_without_strict_flag_sends_no_schema(monkeypatch):
    from app.core.inference.schemas.strict_outputs import SPECIALIST_STRICT_SCHEMA

    monkeypatch.setattr(settings, "LLM_STRICT_SCHEMA", False)
    router, client = _router_with(monkeypatch, {"claims": []})
    asyncio.run(router.generate_structured(
        capability="seo_verification", agent_role="SEO", task_contract="t", json_schema=SPECIALIST_STRICT_SCHEMA))
    assert "json_schema" not in client.generate_chat_completion.call_args.kwargs


def test_strict_schema_objects_are_closed_with_all_fields_required():
    from app.core.inference.schemas.strict_outputs import SPECIALIST_STRICT_SCHEMA

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node.get("additionalProperties") is False
                assert set(node.get("required") or []) == set((node.get("properties") or {}).keys())
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(SPECIALIST_STRICT_SCHEMA)


# ---------------------------------------------------------------- 2. two-point prompt caching

def test_compiler_returns_shared_and_evidence_cache_points(monkeypatch):
    from app.core.inference.prompt_compiler import PromptCompiler
    from app.core.inference.llm_client import build_cached_user_content

    monkeypatch.setattr(settings, "LLM_PROMPT_CACHING", True)
    pc = PromptCompiler()
    first = pc.compile(agent_role="SEO", task_contract="find issues", evidence_list=[], site_facts={"b": 1, "a": 2})
    follow = pc.compile(agent_role="SEO", task_contract="find issues", evidence_list=[], site_facts={"a": 2, "b": 1},
                        additional_context="TOOL RESULT [get_page]: ...")
    # Same shared part regardless of dict order; the follow-up turn extends the first prompt.
    assert first["user_shared_prefix"] == follow["user_shared_prefix"]
    assert follow["user"].startswith(first["user_evidence_prefix"])
    blocks = build_cached_user_content(follow["user"], [follow["user_shared_prefix"], follow["user_evidence_prefix"]])
    marked = [b for b in blocks if "cache_control" in b]
    assert len(marked) == 2 and "cache_control" not in blocks[-1] and "TOOL RESULT" in blocks[-1]["text"]


def test_cache_points_that_do_not_line_up_are_ignored():
    from app.core.inference.llm_client import build_cached_user_content
    assert build_cached_user_content("abc", ["xyz"]) is None


# ---------------------------------------------------------------- 3. cache pricing

def test_cache_read_pricing_is_model_specific():
    from app.core.inference.pricing import _tokens_cost, cache_read_multiplier

    assert cache_read_multiplier("anthropic/claude-sonnet-5.5") == 0.05
    assert cache_read_multiplier("claude-haiku-4-5") == 0.10
    # 10k input of which 9k cache reads, 0 writes, Sonnet 5.5 at $2/$10
    cost = _tokens_cost(10_000, 0, (2.0, 10.0), cache_read_tokens=9_000, model="anthropic/claude-sonnet-5.5")
    assert cost == pytest.approx(1_000 / 1e6 * 2 + 9_000 / 1e6 * 0.10)


# ---------------------------------------------------------------- 4. critic number check

def _critic_board(claims, evidence):
    return SimpleNamespace(
        claim_registry=SimpleNamespace(get_all=lambda: claims),
        evidence_store=SimpleNamespace(get_all=lambda: evidence),
        site_facts={}, log_step=lambda *a, **k: None,
    )


def test_measured_claim_with_mismatched_number_goes_to_ai_critic(monkeypatch):
    from app.domain.enums import Severity
    from app.domain.models import Claim
    from app.workers.critic_worker import CognitiveCriticWorker

    monkeypatch.setattr(settings, "CRITIC_SKIP_MEASURED", True)
    seen: List[List[str]] = []

    class Router:
        async def generate_structured(self, **kw):
            seen.append([c["claim_id"] for c in json.loads(kw.get("additional_context") or "[]")] if False else ["called"])
            return {"results": [{"claim_id": "c_wrong", "decision": "supported", "rationale": "ok"}]}

    ok = Claim(id="c_ok", statement="14 images have no alt text", severity=Severity.MEDIUM,
               evidence_refs=["ev_1"], production_mode="code_measured")
    wrong = Claim(id="c_wrong", statement="40 images have no alt text", severity=Severity.MEDIUM,
                  evidence_refs=["ev_1"], production_mode="code_measured")
    ev = SimpleNamespace(id="ev_1", url="https://a.io", text="14 images missing alt", value=14)
    asyncio.run(CognitiveCriticWorker("critic", Router()).execute_task("critic", _critic_board([ok, wrong], [ev])))
    assert ok.verified_by == "code_check"
    assert wrong.verified_by == "ai_critic" and seen  # mismatch was reviewed by the AI critic


# ---------------------------------------------------------------- 5. shared discovery cache

def test_sqlite_discovery_cache_round_trip():
    from app.geo.citations import live

    live._LIVE_CITATION_CACHE.clear()
    key = live.shared_discovery_cache_key("claude", "m", True, "en", "best billing platforms #run1")
    live.put_shared_discovery_cache(key, {"raw_content": "answer"})
    live._LIVE_CITATION_CACHE.clear()  # prove it comes from SQLite, not memory
    hit = live.get_shared_discovery_cache(key)
    assert hit and hit["raw_content"] == "answer" and hit.get("cached_at")


@pytest.mark.asyncio
async def test_monitor_reuses_unbranded_answers_but_not_branded(monkeypatch):
    import sys
    from app.intelligence.geo.benchmark_runner import benchmark_runner as runner
    from app.intelligence.geo.adapters.base import BaseGeoEngineAdapter, EngineRawResponse
    from app.geo.models import GEOTestingMode

    br = sys.modules[type(runner).__module__]

    class Engine(BaseGeoEngineAdapter):
        engine_id, display_name, calls = "eng", "eng", 0

        def __init__(self):
            super().__init__(api_key="k", model="m")

        async def execute_query(self, prompt, locale="en-US", client=None):
            Engine.calls += 1
            return EngineRawResponse(engine_id="eng", engine_name="eng", model_version="m", raw_content="An answer.",
                                     citations=["https://g2.com/x"], status_code=200, is_live=True,
                                     testing_mode=GEOTestingMode.API_WITH_SEARCH)

    ad = Engine()
    monkeypatch.setattr(br, "get_adapter", lambda eid: ad)
    from app.geo.benchmark_generator import benchmark_generator
    suite = benchmark_generator.generate_suite(domain="acme.io", brand_name="Acme", industry="billing software", services=["invoicing"])
    branded_q = [q for q in suite.queries if "acme" in q.query_text.lower()][:2]
    unbranded_q = [q for q in suite.queries if "acme" not in q.query_text.lower()][:2]
    assert unbranded_q, "generator produced no unbranded queries"
    suite.queries = branded_q + unbranded_q
    suite.total_queries = len(suite.queries)
    kw = dict(domain="acme.io", brand_name="Acme", industry="billing software", engines=["eng"], repeats=1, suite_override=suite)
    first = await runner.execute_benchmark(**kw)
    calls_first = Engine.calls
    second = await runner.execute_benchmark(**kw)
    branded = [ev for ev in second.evaluations if "acme" in ev.query_text.lower()]
    unbranded = [ev for ev in second.evaluations if "acme" not in ev.query_text.lower()]
    assert unbranded, "expected unbranded discovery queries in the suite"
    # Second run only calls the engine again for branded questions.
    assert Engine.calls - calls_first == len(branded)


# ---------------------------------------------------------------- 6. evidence ranking

def test_evidence_ranking_drops_cross_page_boilerplate_and_ranks_by_task(monkeypatch):
    from app.core.inference.prompt_compiler import PromptCompiler

    monkeypatch.setattr(settings, "EVIDENCE_RANKING", True)
    ev = lambda i, url, text: SimpleNamespace(id=f"ev{i}", url=url, text=text, source_type="page_section", selector="", value=None)
    footer = "Home About Pricing Contact Careers"
    items = [ev(1, "https://a.io/1", footer), ev(2, "https://a.io/2", footer), ev(3, "https://a.io/3", footer),
             ev(4, "https://a.io/4", "Product schema missing on pricing page"),
             ev(5, "https://a.io/5", "Team photo gallery with captions")]
    out = PromptCompiler()._rank_evidence(items, lambda e: 1, "Schema specialist: check product schema on pricing pages")
    texts = [e.text for e in out]
    assert texts.count(footer) == 1
    assert texts[0] == "Product schema missing on pricing page"


# ---------------------------------------------------------------- 7. template copywriting

def test_template_helpers_detect_similarity_and_leaked_facts():
    from app.crawl.page_intelligence import _body_similarity, _foreign_terms_in_copy

    a = SimpleNamespace(body_text="Blue widget 200mm steel frame warranty shipping", title="Blue Widget", h1=["Blue Widget"], meta_description="")
    b = SimpleNamespace(body_text="Red gadget 150mm steel frame warranty shipping", title="Red Gadget", h1=["Red Gadget"], meta_description="")
    assert 0.0 < _body_similarity(a, b) < 1.0
    leaked = SimpleNamespace(suggested=SimpleNamespace(model_dump_json=lambda: json.dumps({"h1": "Blue Widget for teams"})))
    clean = SimpleNamespace(suggested=SimpleNamespace(model_dump_json=lambda: json.dumps({"h1": "Red Gadget for teams"})))
    assert "widget" in _foreign_terms_in_copy(leaked, b, a)
    assert not _foreign_terms_in_copy(clean, b, a)


@pytest.mark.asyncio
async def test_template_plan_writes_representatives_then_adapts_the_rest(monkeypatch):
    from app.crawl.page_intelligence import PageIntelligenceAgent
    from app.domain.models import BusinessProfile, PageReport

    monkeypatch.setattr(settings, "COPY_TEMPLATE_ADAPT", True)
    sec = [SimpleNamespace(section_role="hero"), SimpleNamespace(section_role="specs")]
    pages = [SimpleNamespace(url=f"https://shop.io/product/item-{i}", page_type="product", sections=sec,
                             body_text=f"item {i}", title=f"Item {i}", h1=[f"Item {i}"], page_credits=1) for i in range(10)]
    seen: Dict[str, Any] = {}

    async def fake_analyze(self, page, profile, blackboard=None, enable_llm_copy=True, model_tier="reasoning_model", adapt_from=None, **_kw):
        seen[page.url] = adapt_from
        copy = SimpleNamespace(llm_status="ok", suggested=SimpleNamespace(), issues=[], score=80)
        return SimpleNamespace(url=page.url, copywriting=copy, overall_score=80, findings=[])

    monkeypatch.setattr(PageIntelligenceAgent, "_analyze_page", fake_analyze)
    agent = PageIntelligenceAgent(model_router=None)
    board = SimpleNamespace(pages=pages, business_profile=BusinessProfile(), blackboard_state={"budget_plan": {}},
                            page_reports=[], evidence_store=SimpleNamespace(get_all=lambda: []))
    try:
        await agent.run(board)
    except Exception:
        pass  # downstream finding registration needs a full blackboard; the plan is what we check
    full = [u for u, a in seen.items() if a is None]
    adapted = [u for u, a in seen.items() if a is not None]
    assert len(full) == 2 and len(adapted) == 8


# ---------------------------------------------------------------- 8. report batches

class _FakeBatches:
    def __init__(self, ends: bool):
        self.ends, self.cancelled = ends, False

    async def create(self, requests):
        self.custom_id = requests[0]["custom_id"]
        self.params = requests[0]["params"]
        return SimpleNamespace(id="b1", processing_status="ended" if self.ends else "in_progress")

    async def retrieve(self, bid):
        return SimpleNamespace(id=bid, processing_status="in_progress")

    async def cancel(self, bid):
        self.cancelled = True

    async def results(self, bid):
        cid = self.custom_id

        async def gen():
            yield SimpleNamespace(custom_id=cid, result=SimpleNamespace(type="succeeded", message="MSG"))
        return gen()


def test_batch_returns_message_and_merges_extra_body(monkeypatch):
    from app.core.inference.llm_client import _anthropic_via_batch

    fb = _FakeBatches(ends=True)
    client = SimpleNamespace(messages=SimpleNamespace(batches=fb))
    msg = asyncio.run(_anthropic_via_batch(client, {"model": "m", "max_tokens": 5, "messages": [], "extra_body": {"temperature": 0.2}}))
    assert msg == "MSG"
    assert fb.params["temperature"] == 0.2 and "extra_body" not in fb.params


def test_batch_times_out_cancels_and_falls_back(monkeypatch):
    from app.core.inference.llm_client import _anthropic_via_batch

    monkeypatch.setattr(settings, "REPORTS_BATCH_TIMEOUT_SECONDS", 0.05, raising=False)
    monkeypatch.setattr(settings, "REPORTS_BATCH_POLL_SECONDS", 0.01, raising=False)
    fb = _FakeBatches(ends=False)
    client = SimpleNamespace(messages=SimpleNamespace(batches=fb))
    assert asyncio.run(_anthropic_via_batch(client, {"model": "m", "max_tokens": 5, "messages": []})) is None
    assert fb.cancelled


def test_batch_mode_needs_both_context_and_flag(monkeypatch):
    from app.core.inference.llm_client import report_batch_active, report_batch_mode

    monkeypatch.setattr(settings, "REPORTS_VIA_BATCH", True)
    assert not report_batch_active()
    with report_batch_mode():
        assert report_batch_active()
    monkeypatch.setattr(settings, "REPORTS_VIA_BATCH", False)
    with report_batch_mode():
        assert not report_batch_active()


@pytest.mark.asyncio
async def test_cached_claude_calls_prefer_one_openrouter_provider(monkeypatch):
    """Providers keep separate caches; without a preferred provider, follow-up turns missed the cache live."""
    import httpx
    from app.core.inference.llm_client import LLMClient

    monkeypatch.setattr(settings, "LLM_PROMPT_CACHING", True)
    bodies = []

    async def fake_post(self, url, *a, **k):
        bodies.append(k.get("json"))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}], "usage": {}}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    c = LLMClient(provider="openrouter")
    common = dict(provider="openrouter", base_url="https://openrouter.ai/api/v1", api_key="k", extra_headers={},
                  system_prompt="s", user_prompt="SHARED\n\nREST", user_shared_prefix="SHARED", user_cache_points=["SHARED"])
    await c._single_chat_completion(model="anthropic/claude-sonnet-5.5", **common)
    await c._single_chat_completion(model="qwen/qwen3.8-flash", **common)
    assert bodies[0]["provider"] == {"order": ["Anthropic"], "allow_fallbacks": True}
    assert "provider" not in bodies[1]
