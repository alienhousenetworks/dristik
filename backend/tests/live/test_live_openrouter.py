"""
Live OpenRouter checks for the paths an Enterprise audit actually uses.

Costs real money. Runs only with RUN_LIVE_OPENROUTER=1. Every test first reads the key's
spend from OpenRouter and skips once LIVE_MAX_SPEND_USD (default $2.50) has been used in
this session, so a $5 key is never exhausted. Measurements are appended to the JSON file at
LIVE_REPORT_PATH (default: a temp file) for the cost model.

    RUN_LIVE_OPENROUTER=1 LIVE_REPORT_PATH=/tmp/live.json pytest -q tests/live -s
"""
import asyncio
import json
import os
import tempfile
import time
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import httpx
import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_OPENROUTER") != "1",
    reason="Live OpenRouter tests spend money; set RUN_LIVE_OPENROUTER=1 to run.",
)

OR = "https://openrouter.ai/api/v1"
MAX_SPEND = float(os.environ.get("LIVE_MAX_SPEND_USD") or 2.5)
REPORT = os.environ.get("LIVE_REPORT_PATH") or os.path.join(tempfile.gettempdir(), "dristik_live_openrouter.json")
REASONING_MODEL = os.environ.get("LIVE_REASONING_MODEL") or "anthropic/claude-sonnet-5.5"
FAST_MODEL = os.environ.get("LIVE_FAST_MODEL") or "openai/gpt-6-luna"

# The six citation engines the gateway runs (AI_CITATION_*_MODEL in backend/.env).
ENGINES = {
    "claude": os.environ.get("AI_CITATION_CLAUDE_MODEL") or "anthropic/claude-haiku-4.5",
    "gemini": os.environ.get("AI_CITATION_GEMINI_MODEL") or "google/gemini-3.8-flash",
    "chatgpt": os.environ.get("AI_CITATION_CHATGPT_MODEL") or "openai/gpt-6.1-sol",
    "qwen": os.environ.get("AI_CITATION_QWEN_MODEL") or "qwen/qwen3.8-flash",
    "deepseek": os.environ.get("AI_CITATION_DEEPSEEK_MODEL") or "deepseek/deepseek-v4.1-flash",
    "perplexity": os.environ.get("AI_CITATION_PERPLEXITY_MODEL") or "perplexity/sonar",
}
DISCOVERY_Q = "What are the best invoicing and billing software platforms for small businesses? Cite sources."


def _key() -> str:
    from app.core.config import settings
    k = settings.OPENROUTER_API_KEY or os.environ.get("OPENROUTER_API_KEY") or ""
    assert k, "OPENROUTER_API_KEY is not configured"
    return k


def _usage() -> float:
    r = httpx.get(f"{OR}/key", headers={"Authorization": f"Bearer {_key()}"}, timeout=20)
    r.raise_for_status()
    return float((r.json().get("data") or {}).get("usage") or 0.0)


_START: Dict[str, float] = {}


def _record(name: str, **data: Any) -> None:
    rows: List[Dict[str, Any]] = []
    if os.path.exists(REPORT):
        try:
            rows = json.load(open(REPORT))
        except Exception:
            rows = []
    rows.append({"test": name, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), **data})
    json.dump(rows, open(REPORT, "w"), indent=1)


@pytest.fixture(autouse=True)
def budget_guard(request):
    if "start" not in _START:
        _START["start"] = _usage()
    spent = _usage() - _START["start"]
    if spent >= MAX_SPEND:
        pytest.skip(f"Live spend cap reached (${spent:.2f} of ${MAX_SPEND:.2f}).")
    before = _usage()
    yield
    time.sleep(4)  # OpenRouter usage accounting lags a few seconds
    _record(request.node.name + "::key_delta", usd=round(_usage() - before, 5))


def _chat(model: str, messages: List[Dict[str, Any]], **extra: Any) -> Dict[str, Any]:
    body = {"model": model, "messages": messages, "usage": {"include": True}, **extra}
    r = httpx.post(f"{OR}/chat/completions", headers={"Authorization": f"Bearer {_key()}"}, json=body, timeout=180)
    assert r.status_code == 200, f"HTTP {r.status_code}: {r.text[:300]}"
    return r.json()


def _usage_row(data: Dict[str, Any]) -> Dict[str, Any]:
    u = data.get("usage") or {}
    return {
        "model": data.get("model"),
        "prompt_tokens": u.get("prompt_tokens"),
        "completion_tokens": u.get("completion_tokens"),
        "reasoning_tokens": (u.get("completion_tokens_details") or {}).get("reasoning_tokens"),
        "cached_tokens": (u.get("prompt_tokens_details") or {}).get("cached_tokens"),
        "cache_write_tokens": (u.get("prompt_tokens_details") or {}).get("cache_write_tokens"),
        "cost": u.get("cost"),
    }


# ---------------------------------------------------------------- 1. key and models

def test_key_and_all_models_available():
    k = _key()
    r = httpx.get(f"{OR}/key", headers={"Authorization": f"Bearer {k}"}, timeout=20)
    assert r.status_code == 200
    for mid in [REASONING_MODEL, FAST_MODEL, *ENGINES.values()]:
        e = httpx.get(f"{OR}/models/{mid}/endpoints", headers={"Authorization": f"Bearer {k}"}, timeout=20)
        assert e.status_code == 200 and (e.json().get("data") or {}).get("endpoints"), f"{mid} has no endpoints"


# ---------------------------------------------------------------- 2. tracker search path

@pytest.mark.parametrize("engine", list(ENGINES))
def test_tracker_engine_returns_search_grounded_citations(engine):
    from app.geo.citations.tracker import AiCitationTracker

    model = ENGINES[engine]
    with patch.dict("os.environ", {"AI_CITATION_OPENROUTER_SEARCH_MODE": "auto", "AI_CITATION_WEB_SEARCH": "true"}):
        res = asyncio.run(AiCitationTracker()._query_openrouter_engine(DISCOVERY_Q, model, _key()))
    _record(f"tracker::{engine}", model=model, grounded=res.get("search_grounded"), mode=res.get("search_mode_used"),
            citations=len(res.get("citations") or []), error=res.get("error"))
    assert res.get("error") is None, res.get("error")
    assert res["search_grounded"] is True
    assert res["citations"] and all(str(c).startswith("http") for c in res["citations"])
    assert res["content"].strip()


# ---------------------------------------------------------------- 3. live monitor adapter path

@pytest.mark.parametrize("engine", list(ENGINES))
def test_monitor_adapter_answers_with_live_search(engine):
    from app.geo.adapters.openai_search import OpenAISearchAdapter
    from app.geo.models import GEOTestingMode

    model = ENGINES[engine]
    ad = OpenAISearchAdapter(api_key=_key(), model=model, base_url=OR, engine_id=engine, display_name=engine)
    with patch.dict("os.environ", {"AI_CITATION_OPENROUTER_SEARCH_MODE": "auto", "AI_CITATION_WEB_SEARCH": "true"}):
        res = asyncio.run(ad.execute_query(DISCOVERY_Q))
    _record(f"monitor::{engine}", model=model, reported_model=res.model_version, mode=str(res.testing_mode),
            search_mode=res.tool_use_metadata.get("search_mode"), citations=len(res.citations),
            prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens, error=res.error)
    assert res.error is None and res.status_code == 200, res.error
    assert res.testing_mode == GEOTestingMode.API_WITH_SEARCH
    assert res.citations
    # The answer comes from the requested model family, never a substitute.
    assert model.split("/")[0].split("-")[0] in (res.model_version or "").lower() or res.model_version == model


# ---------------------------------------------------------------- 4. tracker end to end

def test_tracker_dashboard_end_to_end(tmp_path):
    from app.core.config import settings
    from app.geo.citations.tracker import AiCitationTracker

    env = {
        "AI_CITATION_PROVIDER": "openrouter",
        "AI_CITATION_CROSS_PROVIDER": "true",
        "AI_CITATION_OPENROUTER_SEARCH_MODE": "auto",
        "AI_CITATION_WEB_SEARCH": "true",
        "AI_CITATION_JUDGE_ENABLED": "false",
        "AI_CITATION_SAMPLES": "1",
        "AI_CITATION_HISTORY_DIR": str(tmp_path),
        "PERPLEXITY_API_KEY": "",
        # Recommended production setting: Qwen otherwise thinks for 3-6k tokens (~60-90s) per answer.
        "AI_CITATION_REASONING_CAPS": os.environ.get("AI_CITATION_REASONING_CAPS") or "qwen/qwen3.8-flash=400",
        **{f"AI_CITATION_{k.upper()}_MODEL": v for k, v in ENGINES.items()},
        **{f"AI_CITATION_{k.upper()}_ACTIVE": "true" for k in ENGINES},
        **{f"AI_CITATION_{k.upper()}_PROVIDER": "openrouter" for k in ENGINES},
        **{f"AI_CITATION_{k}_ACTIVE": "false" for k in ("GROK", "KIMI", "LLAMA")},
    }
    with patch.dict("os.environ", env), patch.object(settings, "PERPLEXITY_API_KEY", None):
        dash = asyncio.run(AiCitationTracker().track_buyer_queries(
            domain="freshbooks.com", biz_name="FreshBooks", niche="invoicing software"))
    rows = [e for q in dash.tracked_queries for e in q.engines]
    _record("tracker::dashboard", is_live=dash.is_live, measured=dash.engines_measured_count,
            total=dash.engines_total_count, score=dash.overall_ai_citation_score,
            discovery_citation=dash.discovery_citation_rate, branded_mention=dash.branded_mention_rate,
            breakdown=dash.engines_breakdown, errors=dash.engine_errors[:6],
            grounded_rows=sum(1 for r in rows if r.search_grounded), rows=len(rows))
    assert dash.is_live, dash.failure_reason
    assert dash.engines_measured_count >= 4, dash.engine_errors
    assert dash.branded_mention_rate is not None and dash.discovery_citation_rate is not None
    for r in rows:
        if r.extractability_health not in ("UNAVAILABLE", "DISABLED"):
            assert r.search_grounded, f"{r.engine} counted without search grounding"


# ---------------------------------------------------------------- 5. main audit models

def _router_env():
    return patch.dict("os.environ", {
        "OPENROUTER_MODEL_REASONING": REASONING_MODEL,
        "OPENROUTER_MODEL_FAST": FAST_MODEL,
        "AI_DEPTH_MODE": "tiered_frontier",
    })


def _specialist_context() -> str:
    page = ("Acme Billing offers recurring invoices, payment reminders and multi-currency support for agencies. "
            "Pricing starts at $19 per month. The pricing page has no FAQ and no Product schema. "
            "Hero copy: 'Get paid faster'. H1 missing on /features. 14 images lack alt text. ")
    return "\n".join(f"[EV-{i:03d}] https://acme-billing.example/p{i} :: {page}" for i in range(120))  # ~10k tokens


@pytest.mark.parametrize("tier,model_env", [("reasoning_model", "OPENROUTER_MODEL_REASONING"), ("fast_slm", "OPENROUTER_MODEL_FAST")])
def test_main_model_structured_specialist_call(tier, model_env):
    from app.core.config import settings
    from app.core.inference.model_router import ModelRouter

    with _router_env(), patch.object(settings, "OPENROUTER_MODEL_REASONING", REASONING_MODEL), \
            patch.object(settings, "OPENROUTER_MODEL_FAST", FAST_MODEL), patch.object(settings, "LLM_MODEL", None):
        router = ModelRouter()
        raw = asyncio.run(router.generate_structured(
            capability="seo_verification" if tier == "reasoning_model" else "page_section_digest",
            agent_role="On-page SEO specialist",
            task_contract="Find the most important on-page SEO problems in the evidence. Return claims only for issues the evidence shows.",
            output_schema_desc='{"claims":[{"statement":"string","severity":"LOW|MEDIUM|HIGH|CRITICAL","evidence_refs":["EV-###"],"recommendation":"string"}]}',
            additional_context=_specialist_context(),
            site_facts={"business_name": "Acme Billing", "industry": "invoicing software"},
            model_tier=tier,
            max_tokens=3000,
            provider_override="openrouter",
        ))
        t = router.telemetry.get_data()
    _record(f"main::{tier}", model=os.environ.get(model_env) or (REASONING_MODEL if tier == "reasoning_model" else FAST_MODEL),
            calls=t.model_calls_count, input_tokens=t.input_tokens, output_tokens=t.output_tokens,
            cost=round(t.estimated_cost_usd or 0, 5), models=t.models_used, claims=len((raw or {}).get("claims") or []))
    assert isinstance(raw, dict) and isinstance(raw.get("claims"), list) and raw["claims"], raw
    assert t.model_calls_count >= 1
    expected = REASONING_MODEL if tier == "reasoning_model" else FAST_MODEL
    # The model that actually answered must be the one configured, not a provider default.
    assert any(expected in str(m) for m in (t.models_used or [])), f"served by {t.models_used}, expected {expected}"


# ---------------------------------------------------------------- 6. measurements for the optimisation plan

def test_prompt_cache_reads_on_second_call():
    shared = "You are an SEO auditor. Site facts and audit brief follow.\n" + _specialist_context()[:24000]
    msgs = lambda q: [{"role": "user", "content": [
        {"type": "text", "text": shared, "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": q},
    ]}]
    first = _chat(REASONING_MODEL, msgs("List the top issue in one sentence."), max_tokens=300)
    time.sleep(2)
    second = _chat(REASONING_MODEL, msgs("List the second issue in one sentence."), max_tokens=300)
    a, b = _usage_row(first), _usage_row(second)
    _record("measure::prompt_cache", first=a, second=b)
    assert (b["cached_tokens"] or 0) > 0, f"no cache read on second call: {b}"


def test_strict_json_schema_output():
    schema = {"type": "object", "additionalProperties": False, "required": ["claims"], "properties": {"claims": {
        "type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["statement", "severity"],
                                   "properties": {"statement": {"type": "string"},
                                                  "severity": {"type": "string", "enum": ["LOW", "MEDIUM", "HIGH", "CRITICAL"]}}}}}}
    data = _chat(REASONING_MODEL, [{"role": "user", "content": "Two SEO issues for a page with no H1 and 14 images without alt text."}],
                 max_tokens=600, response_format={"type": "json_schema", "json_schema": {"name": "claims", "strict": True, "schema": schema}})
    content = data["choices"][0]["message"]["content"]
    parsed = json.loads(content)
    _record("measure::strict_json", usage=_usage_row(data), claims=len(parsed.get("claims") or []))
    assert isinstance(parsed["claims"], list) and parsed["claims"]
    assert all(c["severity"] in ("LOW", "MEDIUM", "HIGH", "CRITICAL") for c in parsed["claims"])


def test_reasoning_tokens_default_vs_low_effort():
    prompt = [{"role": "user", "content": "Evidence:\n" + _specialist_context()[:16000] +
               "\n\nReturn JSON {\"claims\":[{\"statement\":\"...\",\"severity\":\"...\"}]} with the 3 most important SEO issues."}]
    default = _chat(REASONING_MODEL, prompt, max_tokens=4000)
    low = _chat(REASONING_MODEL, prompt, max_tokens=4000, reasoning={"effort": "low"})
    _record("measure::effort", default=_usage_row(default), low=_usage_row(low))
    for d in (default, low):
        assert d["choices"][0]["message"]["content"].strip()
