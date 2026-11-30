"""Tests for Tier 1 Changes 1 & 2: Prompt caching, cache pricing, and strict JSON schema."""
from app.core.config import settings
from app.core.inference.llm_client import build_strict_json_response_format
from app.core.inference.pricing import price_call
from app.core.inference.prompt_compiler import PromptCompiler


def test_prompt_caching_orders_shared_prefix_and_strips_volatile_keys(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROMPT_CACHING", True)
    compiler = PromptCompiler()
    p1 = compiler.compile(
        agent_role="SEO Auditor",
        task_contract="Check headings",
        evidence_list=[],
        site_facts={"b": 2, "a": 1, "run_id": "run_1", "timestamp": "2026-11-30T00:00:00Z"},
    )
    p2 = compiler.compile(
        agent_role="SEO Auditor",
        task_contract="Check meta tags",
        evidence_list=[],
        site_facts={"a": 1, "b": 2, "run_id": "run_2", "timestamp": "2026-11-30T01:00:00Z"},
    )
    assert p1["user_shared_prefix"] == p2["user_shared_prefix"]
    assert "run_id" not in p1["user_shared_prefix"]
    assert "timestamp" not in p1["user_shared_prefix"]
    assert p1["user"].startswith(p1["user_shared_prefix"])


def test_cache_token_pricing_applies_read_discount_and_write_surcharge():
    # claude-sonnet-4-6: $3/M input, $15/M output
    # 1M total input = 200k uncached ($0.60) + 600k cache read ($0.18) + 200k cache write ($0.75) = $1.53
    # 0 output = $0.00
    quote = price_call(
        provider="anthropic",
        model="claude-sonnet-4-6",
        input_tokens=1_000_000,
        output_tokens=0,
        cache_read_tokens=600_000,
        cache_write_tokens=200_000,
    )
    assert quote.cost_usd == 1.53


def test_strict_json_schema_format_respects_flag_and_provider(monkeypatch):
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
    monkeypatch.setattr(settings, "LLM_STRICT_SCHEMA", False)
    assert build_strict_json_response_format("openrouter", "anthropic/claude-sonnet-4-6", schema) is None

    monkeypatch.setattr(settings, "LLM_STRICT_SCHEMA", True)
    fmt = build_strict_json_response_format("openrouter", "anthropic/claude-sonnet-4-6", schema)
    assert fmt is not None
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["schema"] == schema

    # Unsupported provider falls back cleanly to None
    assert build_strict_json_response_format("groq", "llama-3.3-70b-versatile", schema) is None
