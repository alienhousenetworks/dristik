"""
Dristik AI Real AI Citation Tracker (Hero Feature)
Monitors real commercial buyer queries across the top 8 AI Answer Engines.
Fails closed with an exact reason and a next step — never a silent spinner.
"""
import os
import re
import math
import asyncio
import itertools
import httpx
from urllib.parse import urlparse
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional, Tuple
from pydantic import BaseModel, Field

from app.core.config import settings, Settings, ANTHROPIC_DEFAULT_FAST, GROQ_DEFAULT_REASONING

def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name) or default)
    except (TypeError, ValueError):
        return default


ENGINE_TIMEOUT_SECONDS = 15.0
# Provider-side web search adds 5-30s per call; give grounded calls their own budget.
SEARCH_ENGINE_TIMEOUT_SECONDS = _env_float("AI_CITATION_SEARCH_TIMEOUT", 45.0)
# Each engine call has its own limit, so a slow engine is marked as timed out instead of the
# overall limit discarding every engine's finished results.
ENGINE_CALL_TIMEOUT_SECONDS = _env_float("AI_CITATION_ENGINE_CALL_TIMEOUT", 100.0)
DASHBOARD_TIMEOUT_SECONDS = _env_float("AI_CITATION_DASHBOARD_TIMEOUT", 240.0)


def reasoning_cap_for(model: str) -> Optional[int]:
    """
    Optional per-model reasoning token cap for citation calls, from
    AI_CITATION_REASONING_CAPS="qwen/qwen3.8-flash=400,other/model=800". Off by default so each
    model answers as it normally would; set it for models that think for minutes before answering.
    """
    env_val = os.environ.get("AI_CITATION_REASONING_CAPS")
    # A set-but-empty environment value means "no caps" and overrides backend/.env.
    raw = env_val if env_val is not None else (getattr(settings, "AI_CITATION_REASONING_CAPS", "") or "")
    for part in str(raw).split(","):
        name, _, val = part.strip().partition("=")
        if name.strip().lower() == (model or "").strip().lower() and val.strip().isdigit():
            return int(val.strip())
    return None

# Providers whose citation call in this module runs a verified, provider-native live search
# and returns structured source metadata. Everything else answers from model memory only.
SEARCH_CAPABLE_PROVIDERS = {
    "anthropic", "claude",          # Anthropic web_search server tool
    "gemini", "google",             # Gemini Google Search grounding
    "openai",                       # OpenAI Responses API web_search tool
    "perplexity",                   # Sonar native search
    "openrouter",                   # OpenRouter web plugin / Sonar
}

# Hosts that appear in provider citation metadata but are search plumbing, not sources.
_INFRA_HOST_SUFFIXES = ("vertexaisearch.cloud.google.com", "openrouter.ai", "dristik.ai")


class EngineQueryResult(BaseModel):
    engine: str
    was_mentioned: bool
    position: Optional[int] = None
    was_cited: bool
    cited_url: Optional[str] = None
    source_used: str = "—"
    is_factually_correct: Optional[bool] = None
    answer_completeness: str = "Missing" # "Complete" | "Partial" | "Missing" | "Diverted"
    brand_accuracy: str = "Unverified" # "Accurate" | "Distorted" | "Omitted"
    competitor_confusion: bool = False
    has_hallucination: bool = False
    hallucination_note: Optional[str] = None
    competitor_cited_instead: Optional[str] = None
    source_domains_used: List[str] = Field(default_factory=list)
    synthesized_snippet: str
    extractability_health: str
    cited_passage: Optional[str] = None
    prominence_rank: Optional[int] = None
    claim_accuracy: str = "ACCURATE"
    sentiment_framing: str = "NEUTRAL"
    competitor_displacement_reason: Optional[str] = None
    word_count_impression_pct: Optional[float] = None
    position_adjusted_impression_pct: Optional[float] = None
    dristik_adjusted_impression_pct: Optional[float] = None
    unlinked_brand_mentions: int = 0
    sample_count: int = 1
    citation_probability: Optional[float] = None
    # True only when the provider returned structured search-source metadata for this answer.
    search_grounded: bool = False
    failure_reason: Optional[str] = None
    failure_code: Optional[str] = None


class ObservatorySnapshot(BaseModel):
    query_id: str
    buyer_query: str
    engine: str
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    was_cited: bool
    prominence_rank: Optional[int] = None
    cited_url: Optional[str] = None
    cited_passage: Optional[str] = None
    sentiment_framing: str = "NEUTRAL"
    competitor_cited: Optional[str] = None
    competitor_displacement_reason: Optional[str] = None


class RealBuyerQueryEvaluation(BaseModel):
    query_id: str
    buyer_query: str
    commercial_intent: str
    query_type: str = "discovery"  # "discovery" (unbranded) | "branded_accuracy"
    monthly_search_volume: Optional[int] = None
    engines: List[EngineQueryResult] = Field(default_factory=list)
    overall_citation_status: str
    primary_competitor_capturing: str
    recommended_action: str


class AiCitationTrackingDashboard(BaseModel):
    target_domain: str
    total_queries_tracked: int
    overall_ai_citation_score: Optional[int] = None
    # Unbranded queries: how often engines cite the target domain when the buyer never names it.
    discovery_citation_rate: Optional[float] = None
    discovery_mention_rate: Optional[float] = None
    # Branded queries: how often engines recognise / cite the brand when asked about it by name.
    branded_mention_rate: Optional[float] = None
    branded_citation_rate: Optional[float] = None
    citation_rate_ci: Optional[Tuple[float, float]] = None
    mention_rate_ci: Optional[Tuple[float, float]] = None
    word_count_impression_pct: Optional[float] = None
    word_count_impression_ci: Optional[Tuple[float, float]] = None
    position_adjusted_impression_pct: Optional[float] = None
    dristik_adjusted_impression_pct: Optional[float] = None
    total_cost_usd: float = 0.0
    score_delta_vs_previous: Optional[float] = None
    # None = engine not measured (never shown as a fake 0%).
    engines_breakdown: Dict[str, Optional[float]] = Field(default_factory=dict)
    search_grounded_engines: List[str] = Field(default_factory=list)
    ungrounded_engines: List[str] = Field(default_factory=list)
    tracked_queries: List[RealBuyerQueryEvaluation] = Field(default_factory=list)
    observatory_snapshots: List[ObservatorySnapshot] = Field(default_factory=list)
    critical_ai_blindspots: List[str] = Field(default_factory=list)
    is_live: bool = False
    provider_used: Optional[str] = None
    status_message: Optional[str] = None
    engines_measured_count: int = 0
    engines_total_count: int = 9
    failure_reason: Optional[str] = None
    failure_code: Optional[str] = None
    next_steps: List[str] = Field(default_factory=list)
    engine_errors: List[str] = Field(default_factory=list)


def _parse_bool(val: Any, default: bool = True) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "on", "t"):
        return True
    if s in ("0", "false", "no", "off", "f"):
        return False
    return default


def _engine_active(flag_name: str, has_key: bool) -> bool:
    """Honor an explicit ACTIVE flag; otherwise enable only when a key exists."""
    raw = os.environ.get(flag_name)
    if raw is None and hasattr(settings, flag_name):
        val = getattr(settings, flag_name)
        if val is not None:
            raw = str(val)
    if raw is not None and str(raw).strip() != "":
        return _parse_bool(raw, default=False)
    return bool(has_key)


def _provider_family(provider: str) -> set:
    p = (provider or "").lower().strip()
    groups = (
        {"anthropic", "claude"},
        {"gemini", "google"},
        {"groq"},
        {"openrouter"},
        {"openai"},
        {"together"},
        {"nvidia", "nvidiaapi", "nim"},
        {"perplexity"},
        {"deepseek"},
        {"xai", "grok"},
        {"moonshot", "kimi"},
        {"qwen", "alibaba", "dashscope"},
    )
    for group in groups:
        if p in group:
            return group
    return {p} if p else set()


# The six live-citation models. They share the admin's main gateway key.
# OpenRouter and Together both speak the OpenAI chat API, so one key covers all six.
GATEWAY_SIX = ("claude", "gemini", "chatgpt", "qwen", "deepseek", "perplexity")
GATEWAY_MODEL_DEFAULTS = {
    "claude": "anthropic/claude-haiku-4.5",
    "gemini": "google/gemini-3.8-flash",
    "chatgpt": "openai/gpt-oss-20b",
    "qwen": "qwen/qwen3.8-flash",
    "deepseek": "deepseek/deepseek-v4.1-flash",
    "perplexity": "perplexity/sonar",
}


_OPENROUTER_RR_COUNTER = itertools.count()


def _openrouter_key_pool() -> List[str]:
    keys: List[str] = []
    if hasattr(settings, "get_openrouter_api_keys"):
        keys.extend(settings.get_openrouter_api_keys())
    for env_name in ("OPENROUTER_API_KEY", "OPENROUTER_API_KEY2", "OPENROUTER_API_KEY3", "OPENROUTER_API_KEYS"):
        raw = os.environ.get(env_name)
        if not raw:
            continue
        for part in str(raw).split(","):
            k = part.strip()
            if k and k not in keys:
                keys.append(k)
    return keys


def _next_openrouter_key() -> str:
    keys = _openrouter_key_pool()
    if not keys:
        return ""
    return keys[next(_OPENROUTER_RR_COUNTER) % len(keys)]


def main_citation_gateway() -> Optional[Tuple[str, str]]:
    """
    The admin's main multi-model provider, when it can host all six citation models.
    Returns (provider, api_key) for openrouter or together. A native vendor such as
    Anthropic stays None so it is not asked to impersonate the other five.
    """
    env_llm = (os.environ.get("LLM_PROVIDER") or "").lower().strip()
    settings_llm = (getattr(settings, "LLM_PROVIDER", None) or "").lower().strip()
    # Match the provider filter below: a non-OpenRouter choice wins over a
    # leftover OpenRouter value, and the process env wins over settings.
    if env_llm and env_llm != "openrouter":
        chosen = env_llm
    elif settings_llm and settings_llm != "openrouter":
        chosen = settings_llm
    else:
        chosen = env_llm or settings_llm
    if chosen in ("", "auto"):
        chosen = (settings.get_active_provider() or "").lower().strip()
    if chosen not in ("openrouter", "together"):
        citation = (
            os.environ.get("AI_CITATION_PROVIDER")
            or getattr(settings, "AI_CITATION_PROVIDER", "")
            or ""
        ).lower().strip()
        cross = os.environ.get("AI_CITATION_CROSS_PROVIDER")
        if cross is None and getattr(settings, "AI_CITATION_CROSS_PROVIDER", False):
            cross = str(settings.AI_CITATION_CROSS_PROVIDER)
        if citation in ("openrouter", "together") and _parse_bool(cross, default=False):
            chosen = citation
        else:
            return None
    if chosen == "openrouter":
        key = _next_openrouter_key()
    else:
        key = settings.TOGETHER_API_KEY or os.environ.get("TOGETHER_API_KEY") or ""
    key = str(key or "").strip()
    if not key:
        return None
    return chosen, key


def _route_six_through_main_gateway(engines: List[Dict[str, Any]]) -> None:
    """Point the six citation models at the one admin gateway. No per-engine key."""
    gateway = main_citation_gateway()
    if not gateway:
        return
    provider, api_key = gateway
    for eng in engines:
        eid = eng.get("id")
        if eid not in GATEWAY_SIX:
            continue
        flag = f"AI_CITATION_{str(eid).upper()}_PROVIDER"
        explicit_provider = (os.environ.get(flag) or getattr(settings, flag, None) or "").lower().strip()
        explicit_key = (os.environ.get(f"AI_CITATION_{str(eid).upper()}_API_KEY") or "").strip()
        # A filled native key is an intentional direct connection. Leave it alone.
        if explicit_provider and explicit_provider not in ("openrouter", "together", "nvidia", "nvidiaapi", "nim") and explicit_key:
            continue
        raw_model = (
            os.environ.get(f"AI_CITATION_{str(eid).upper()}_MODEL")
            or getattr(settings, f"AI_CITATION_{str(eid).upper()}_MODEL", None)
            or ""
        )
        raw_model = str(raw_model).strip()
        if raw_model and ("/" in raw_model or explicit_provider in ("openrouter", "together", "nvidia", "nvidiaapi", "nim")):
            model = raw_model
        else:
            model = GATEWAY_MODEL_DEFAULTS[eid]
        eng["provider"] = provider
        eng["api_key"] = _next_openrouter_key() if provider == "openrouter" else api_key
        eng["model"] = model
        eng["active"] = _engine_active(f"AI_CITATION_{str(eid).upper()}_ACTIVE", True)


def _engine_matches_active_provider(engine_provider: str) -> bool:
    """
    LLM_PROVIDER is the only live inference vendor unless
    AI_CITATION_CROSS_PROVIDER=true opts into multi-engine fan-out.
    """
    cross = os.environ.get("AI_CITATION_CROSS_PROVIDER")
    if cross is None and getattr(settings, "AI_CITATION_CROSS_PROVIDER", False):
        cross = str(settings.AI_CITATION_CROSS_PROVIDER)
    if _parse_bool(cross, default=False):
        return True
    active_citation_prov = (
        os.environ.get("AI_CITATION_PROVIDER")
        or getattr(settings, "AI_CITATION_PROVIDER", "")
        or ""
    ).lower().strip()
    if active_citation_prov:
        if (engine_provider or "").lower().strip() in _provider_family(active_citation_prov):
            return True
    active_env = (os.environ.get("LLM_PROVIDER") or "").lower().strip()
    active_settings = (getattr(settings, "LLM_PROVIDER", None) or "").lower().strip()
    if active_env and active_env != "openrouter":
        active = active_env
    elif active_settings and active_settings != "openrouter":
        active = active_settings
    else:
        active = active_env or active_settings or settings.get_active_provider() or ""
    family = _provider_family(active)
    return (engine_provider or "").lower().strip() in family


# OpenRouter retired moonshotai/kimi-k2 (404: no provider serves it) and x-ai/grok-3-mini
# (404: deprecated, xAI points to Grok 4.3) in Dec 2026. Old .env values are mapped forward.
OPENROUTER_KIMI_MODEL = "moonshotai/kimi-k3"
OPENROUTER_GROK_MODEL = "x-ai/grok-4.3"
_RETIRED_OPENROUTER_KIMI = ("moonshot-v1-8k", "moonshotai/moonshot-v1-8k", "moonshotai/kimi-k2")
_RETIRED_OPENROUTER_GROK = ("grok-2-latest", "x-ai/grok-2-1212", "x-ai/grok-3-mini", "grok-3-mini")


def get_configured_ai_engines() -> List[Dict[str, Any]]:
    """
    Builds the AI answer engines list dynamically from environment variables
    and settings, enabling independent keys, models, providers, and active toggles.
    """
    or_key = _next_openrouter_key()

    def _or_key_if(provider: str) -> str:
        return or_key if provider == "openrouter" else ""

    default_citation_provider = (
        os.environ.get("AI_CITATION_PROVIDER")
        or getattr(settings, "AI_CITATION_PROVIDER", "")
        or ""
    ).lower().strip()

    # 1. Google Gemini
    gemini_explicit_key = os.environ.get("AI_CITATION_GEMINI_API_KEY")
    gemini_native = (
        settings.GEMINI_API_KEY
        or os.environ.get("GEMINI_API_KEY")
        or settings.GOOGLE_API_KEY
        or os.environ.get("GOOGLE_API_KEY")
        or ""
    )
    gemini_provider = (
        os.environ.get("AI_CITATION_GEMINI_PROVIDER")
        or (default_citation_provider if default_citation_provider else None)
        or ("gemini" if (gemini_explicit_key or gemini_native) else "gemini")
    ).lower()
    if gemini_provider == "openrouter":
        gemini_key = gemini_explicit_key or _or_key_if("openrouter")
    else:
        gemini_key = gemini_explicit_key or gemini_native
    gemini_active = _engine_active("AI_CITATION_GEMINI_ACTIVE", bool(gemini_key))
    gemini_model = os.environ.get("AI_CITATION_GEMINI_MODEL") or (
        "google/gemini-3.8-flash" if gemini_provider == "openrouter" else "gemini-2.0-flash"
    )

    # 2. ChatGPT (OpenAI)
    chatgpt_explicit_key = os.environ.get("AI_CITATION_CHATGPT_API_KEY")
    chatgpt_native = settings.OPENAI_API_KEY or os.environ.get("OPENAI_API_KEY") or ""
    chatgpt_provider = (
        os.environ.get("AI_CITATION_CHATGPT_PROVIDER")
        or (default_citation_provider if default_citation_provider else None)
        or ("openai" if (chatgpt_explicit_key or chatgpt_native) else "openai")
    ).lower()
    if chatgpt_provider == "openrouter":
        chatgpt_key = chatgpt_explicit_key or _or_key_if("openrouter")
    else:
        chatgpt_key = chatgpt_explicit_key or chatgpt_native
    chatgpt_active = _engine_active("AI_CITATION_CHATGPT_ACTIVE", bool(chatgpt_key))
    raw_chatgpt_model = os.environ.get("AI_CITATION_CHATGPT_MODEL")
    if chatgpt_provider == "openai":
        # The native Responses API takes bare model ids and needs one that supports web_search.
        chatgpt_model = (raw_chatgpt_model or "gpt-4.1-mini").split("/", 1)[-1]
        if chatgpt_model.startswith("gpt-oss"):
            chatgpt_model = "gpt-4.1-mini"
    else:
        chatgpt_model = raw_chatgpt_model or "openai/gpt-oss-20b"

    # 3. Perplexity (on when a key exists; disable with AI_CITATION_PERPLEXITY_ACTIVE=false)
    perp_explicit_key = os.environ.get("AI_CITATION_PERPLEXITY_API_KEY")
    perp_native = settings.PERPLEXITY_API_KEY or os.environ.get("PERPLEXITY_API_KEY") or ""
    perp_provider = (
        os.environ.get("AI_CITATION_PERPLEXITY_PROVIDER")
        or (default_citation_provider if default_citation_provider else None)
        or ("perplexity" if (perp_explicit_key or perp_native) else "perplexity")
    ).lower()
    if perp_provider == "openrouter":
        perp_key = perp_explicit_key or _or_key_if("openrouter")
    else:
        perp_key = perp_explicit_key or perp_native
    perp_active = _engine_active("AI_CITATION_PERPLEXITY_ACTIVE", bool(perp_key))
    perp_model = os.environ.get("AI_CITATION_PERPLEXITY_MODEL") or ("perplexity/sonar" if perp_provider == "openrouter" else "sonar")

    # 4. Claude (Anthropic)
    claude_explicit_key = os.environ.get("AI_CITATION_CLAUDE_API_KEY")
    claude_native = (
        settings.ANTHROPIC_API_KEY
        or os.environ.get("ANTHROPIC_API_KEY")
        or settings.CLAUDE_API_KEY
        or os.environ.get("CLAUDE_API_KEY")
        or ""
    )
    claude_provider = (
        os.environ.get("AI_CITATION_CLAUDE_PROVIDER")
        or (default_citation_provider if default_citation_provider else None)
        or ("anthropic" if (claude_explicit_key or claude_native) else "anthropic")
    ).lower()
    if claude_provider == "openrouter":
        claude_key = (
            claude_explicit_key
            if (claude_explicit_key and not claude_explicit_key.startswith("sk-ant-"))
            else _or_key_if("openrouter")
        )
    else:
        claude_key = claude_explicit_key or claude_native
    claude_active = _engine_active("AI_CITATION_CLAUDE_ACTIVE", bool(claude_key))
    raw_claude_model = os.environ.get("AI_CITATION_CLAUDE_MODEL")
    if claude_provider == "openrouter":
        claude_model = raw_claude_model or "anthropic/claude-haiku-4.5"
    else:
        native_candidate = raw_claude_model or settings.ANTHROPIC_MODEL or os.environ.get("ANTHROPIC_MODEL")
        claude_model = Settings._coerce_anthropic_model(native_candidate, ANTHROPIC_DEFAULT_FAST)

    # 5. DeepSeek
    deepseek_explicit_key = os.environ.get("AI_CITATION_DEEPSEEK_API_KEY")
    deepseek_native = settings.DEEPSEEK_API_KEY or os.environ.get("DEEPSEEK_API_KEY") or ""
    deepseek_provider = (
        os.environ.get("AI_CITATION_DEEPSEEK_PROVIDER")
        or (default_citation_provider if default_citation_provider else None)
        or ("deepseek" if (deepseek_explicit_key or deepseek_native) else "deepseek")
    ).lower()
    if deepseek_provider == "openrouter":
        deepseek_key = deepseek_explicit_key or _or_key_if("openrouter")
    else:
        deepseek_key = deepseek_explicit_key or deepseek_native
    deepseek_active = _engine_active("AI_CITATION_DEEPSEEK_ACTIVE", bool(deepseek_key))
    deepseek_model = os.environ.get("AI_CITATION_DEEPSEEK_MODEL") or (
        "deepseek/deepseek-v4.1-flash" if deepseek_provider == "openrouter" else "deepseek-chat"
    )

    # 6. Qwen (Alibaba)
    qwen_explicit_key = os.environ.get("AI_CITATION_QWEN_API_KEY")
    qwen_native = (
        getattr(settings, "QWEN_API_KEY", None)
        or os.environ.get("QWEN_API_KEY")
        or os.environ.get("DASHSCOPE_API_KEY")
        or ""
    )
    qwen_provider = (
        os.environ.get("AI_CITATION_QWEN_PROVIDER")
        or (default_citation_provider if default_citation_provider else None)
        or ("qwen" if (qwen_explicit_key or qwen_native) else "qwen")
    ).lower()
    if qwen_provider == "openrouter":
        qwen_key = qwen_explicit_key or _or_key_if("openrouter")
    else:
        qwen_key = qwen_explicit_key or qwen_native
    qwen_active = _engine_active("AI_CITATION_QWEN_ACTIVE", bool(qwen_key))
    qwen_model = os.environ.get("AI_CITATION_QWEN_MODEL") or (
        "qwen/qwen3.8-flash" if qwen_provider == "openrouter" else "qwen-turbo"
    )

    # 7. Kimi (Moonshot AI)
    kimi_explicit_key = os.environ.get("AI_CITATION_KIMI_API_KEY")
    kimi_native = settings.MOONSHOT_API_KEY or os.environ.get("MOONSHOT_API_KEY") or os.environ.get("KIMI_API_KEY") or ""
    kimi_provider = (
        os.environ.get("AI_CITATION_KIMI_PROVIDER")
        or (default_citation_provider if default_citation_provider else None)
        or "moonshot"
    ).lower()
    if kimi_provider == "openrouter":
        kimi_key = kimi_explicit_key or _or_key_if("openrouter")
    else:
        kimi_key = kimi_explicit_key or kimi_native
    kimi_active = _engine_active("AI_CITATION_KIMI_ACTIVE", bool(kimi_key))
    kimi_model = os.environ.get("AI_CITATION_KIMI_MODEL") or (
        OPENROUTER_KIMI_MODEL if kimi_provider == "openrouter" else "moonshot-v1-8k"
    )
    if kimi_provider == "openrouter" and kimi_model in _RETIRED_OPENROUTER_KIMI:
        kimi_model = OPENROUTER_KIMI_MODEL

    # 8. xAI Grok
    grok_explicit_key = os.environ.get("AI_CITATION_GROK_API_KEY")
    grok_native = settings.XAI_API_KEY or os.environ.get("XAI_API_KEY") or os.environ.get("GROK_API_KEY") or ""
    grok_provider = (
        os.environ.get("AI_CITATION_GROK_PROVIDER")
        or (default_citation_provider if default_citation_provider else None)
        or "xai"
    ).lower()
    if grok_provider == "openrouter":
        grok_key = grok_explicit_key or _or_key_if("openrouter")
    else:
        grok_key = grok_explicit_key or grok_native
    grok_active = _engine_active("AI_CITATION_GROK_ACTIVE", bool(grok_key))
    grok_model = os.environ.get("AI_CITATION_GROK_MODEL") or (
        OPENROUTER_GROK_MODEL if grok_provider == "openrouter" else "grok-2-latest"
    )
    if grok_provider == "openrouter" and grok_model in _RETIRED_OPENROUTER_GROK:
        grok_model = OPENROUTER_GROK_MODEL

    # 9. Meta Llama — Dedicated Groq / Together or OpenRouter / NVIDIA
    llama_explicit_key = os.environ.get("AI_CITATION_LLAMA_API_KEY")
    groq_key = settings.GROQ_API_KEY or os.environ.get("GROQ_API_KEY") or ""
    together_key = settings.TOGETHER_API_KEY or os.environ.get("TOGETHER_API_KEY") or ""
    nvidia_key = settings.NVIDIA_API_KEY or os.environ.get("NVIDIA_API_KEY") or ""
    llama_provider = (
        os.environ.get("AI_CITATION_LLAMA_PROVIDER")
        or (default_citation_provider if default_citation_provider else None)
        or ("nvidia" if settings.LLM_PROVIDER in ("nvidia", "nvidiaapi", "nim") else None)
        or ("groq" if groq_key else ("together" if together_key else ("nvidia" if nvidia_key else "groq")))
    ).lower()
    if llama_provider == "openrouter":
        llama_key = llama_explicit_key or _or_key_if("openrouter")
    elif llama_provider == "groq":
        llama_key = llama_explicit_key or groq_key
    elif llama_provider == "together":
        llama_key = llama_explicit_key or together_key
    elif llama_provider in ("nvidia", "nvidiaapi", "nim"):
        llama_key = llama_explicit_key or nvidia_key
    else:
        llama_key = llama_explicit_key or _or_key_if(llama_provider)
    llama_active = _engine_active("AI_CITATION_LLAMA_ACTIVE", bool(llama_key))
    llama_model = os.environ.get("AI_CITATION_LLAMA_MODEL") or (
        GROQ_DEFAULT_REASONING if llama_provider == "groq"
        else ("meta-llama/Llama-3.3-70B-Instruct-Turbo" if llama_provider == "together"
              else "meta/llama-3.3-70b-instruct" if llama_provider in ("nvidia", "nvidiaapi", "nim")
              else "meta-llama/llama-3.3-70b-instruct")
    )
    if llama_provider == "groq":
        llama_model = Settings._coerce_groq_model(llama_model, GROQ_DEFAULT_REASONING)

    engines = [
        {"id": "gemini", "name": "Google Gemini", "category": "Knowledge Graph & Multimodal Discovery", "active": gemini_active, "provider": gemini_provider, "api_key": gemini_key, "model": gemini_model},
        {"id": "chatgpt", "name": "ChatGPT (OpenAI)", "category": "Conversational & Search Grounded", "active": chatgpt_active, "provider": chatgpt_provider, "api_key": chatgpt_key, "model": chatgpt_model},
        {"id": "perplexity", "name": "Perplexity Pro", "category": "Live Real-Time Web Search Citations", "active": perp_active, "provider": perp_provider, "api_key": perp_key, "model": perp_model},
        {"id": "claude", "name": "Claude (Anthropic)", "category": "Reasoning & Technical Synthesis", "active": claude_active, "provider": claude_provider, "api_key": claude_key, "model": claude_model},
        {"id": "deepseek", "name": "DeepSeek", "category": "Open Architecture & Algorithmic Discovery", "active": deepseek_active, "provider": deepseek_provider, "api_key": deepseek_key, "model": deepseek_model},
        {"id": "qwen", "name": "Qwen (Alibaba)", "category": "Multilingual & Frontier Reasoning", "active": qwen_active, "provider": qwen_provider, "api_key": qwen_key, "model": qwen_model},
        {"id": "kimi", "name": "Kimi (Moonshot AI)", "category": "Long Context & Document Grounding", "active": kimi_active, "provider": kimi_provider, "api_key": kimi_key, "model": kimi_model},
        {"id": "grok", "name": "xAI Grok", "category": "Real-Time Discovery & Public Signals", "active": grok_active, "provider": grok_provider, "api_key": grok_key, "model": grok_model},
        {"id": "llama", "name": "Meta Llama 3.3", "category": "Enterprise Open Weights Ecosystem", "active": llama_active, "provider": llama_provider, "api_key": llama_key, "model": llama_model},
    ]
    _route_six_through_main_gateway(engines)
    for eng in engines:
        if eng.get("active") and not _engine_matches_active_provider(str(eng.get("provider") or "")):
            eng["active"] = False
    return engines


AI_ENGINES: List[Dict[str, Any]] = get_configured_ai_engines()

NO_KEY_NEXT_STEPS = [
    "Configure ANTHROPIC_API_KEY, GEMINI_API_KEY, GROQ_API_KEY, OPENROUTER_API_KEY, or PERPLEXITY_API_KEY in backend/.env.",
    "Verify that active engines have valid keys or toggle AI_CITATION_<ENGINE>_ACTIVE=false for unused engines.",
    "Restart the API process after saving the key.",
    "Re-run this tracker. Until an active key is present, citation score stays null (zero-fake standard).",
]


def _snippet_error(status_code: int, body: str) -> str:
    text = (body or "").replace("\n", " ").strip()
    if len(text) > 220:
        text = text[:217] + "..."
    if status_code == 401 or status_code == 403:
        return f"HTTP {status_code} unauthorized. The API key is missing, revoked, or not allowed for this model. {text}"
    if status_code == 402:
        return f"HTTP 402 payment required. The provider account is out of credits. {text}"
    if status_code == 404:
        return f"HTTP 404 model not found. The routed model id is unavailable on this key. {text}"
    if status_code == 429:
        return f"HTTP 429 rate limited. Wait and retry, or switch provider. {text}"
    if status_code >= 500:
        return f"HTTP {status_code} provider outage. {text}"
    if status_code:
        return f"HTTP {status_code}. {text}" if text else f"HTTP {status_code} with empty body."
    return text or "Unknown engine error."


def _normalize_domain(domain: str) -> str:
    d = (domain or "").strip().lower()
    if "://" in d:
        d = urlparse(d).hostname or ""
    d = d.split("/")[0].split(":")[0].strip(".")
    return d[4:] if d.startswith("www.") else d


def _host_of(url: Any) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    try:
        return (urlparse(raw).hostname or "").lower().strip(".")
    except ValueError:
        return ""


def _host_matches(url: Any, target_domain: str) -> bool:
    """Exact host or a real subdomain. example.com.attacker.net and notexample.com do not match."""
    host = _host_of(url)
    target = _normalize_domain(target_domain)
    if not host or not target:
        return False
    return host == target or host.endswith("." + target)


def _is_infra_host(host: str) -> bool:
    return any(host == h or host.endswith("." + h) for h in _INFRA_HOST_SUFFIXES)


def _dedupe(items: List[str]) -> List[str]:
    return list(dict.fromkeys(i for i in items if i))


def _wilson_ci(successes: int, n: int, z: float = 1.96) -> Optional[Tuple[float, float]]:
    """95% Wilson score interval, in percent. None when nothing was measured."""
    if n <= 0:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = (z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / denom
    return (round(max(0.0, centre - half) * 100, 1), round(min(1.0, centre + half) * 100, 1))


def provider_supports_live_search(provider: str) -> bool:
    return (provider or "").lower().strip() in SEARCH_CAPABLE_PROVIDERS


def _anthropic_web_search_tool_type(model: str) -> str:
    """web_search_20260209 needs Claude 4.6+ (and 5.x); older models take the basic variant."""
    m = (model or "").lower()
    if re.search(r"claude-(?:opus|sonnet|haiku|fable|mythos)-(?:[5-9]|4-[6-9])", m):
        return "web_search_20260209"
    return "web_search_20250305"


def _unavailable_dashboard(
    target_domain: str,
    provider_used: Optional[str],
    failure_code: str,
    failure_reason: str,
    next_steps: List[str],
    engine_errors: Optional[List[str]] = None,
) -> AiCitationTrackingDashboard:
    return AiCitationTrackingDashboard(
        target_domain=target_domain,
        total_queries_tracked=0,
        overall_ai_citation_score=None,
        engines_breakdown={},
        tracked_queries=[],
        critical_ai_blindspots=[failure_reason],
        is_live=False,
        provider_used=provider_used,
        status_message=failure_reason if failure_reason.startswith("Live AI citation tracking is UNAVAILABLE")
        else f"Live AI citation tracking is UNAVAILABLE. {failure_reason}",
        engines_measured_count=0,
        engines_total_count=len(AI_ENGINES),
        failure_reason=failure_reason,
        failure_code=failure_code,
        next_steps=next_steps,
        engine_errors=engine_errors or [],
    )


class AiCitationTracker:
    """
    Engine that evaluates real citations and competitor substitutions across
    the top AI search & conversational answer engines.
    """

    # ------------------------------------------------------------------
    # Provider calls. Each returns:
    #   content         – answer text
    #   citations       – URLs the provider attached to the answer (structured metadata only)
    #   search_results  – URLs the provider's search retrieved (may include uncited ones)
    #   search_grounded – True only when the provider returned structured source URLs
    #   error / status_code
    # URLs that appear only inside generated text are never treated as citations.
    # ------------------------------------------------------------------

    @staticmethod
    def _result(
        content: str = "",
        citations: Optional[List[str]] = None,
        search_results: Optional[List[str]] = None,
        error: Optional[str] = None,
        status_code: int = 200,
        require_grounding: bool = True,
    ) -> Dict[str, Any]:
        cites = _dedupe([str(c).strip() for c in (citations or []) if c])
        results = _dedupe([str(c).strip() for c in (search_results or []) if c])
        grounded = bool(cites or results) and error is None
        if error is None and require_grounding and not grounded:
            error = "Provider returned no structured search citations; answer is not search-grounded."
        if error is None and require_grounding and not (content or "").strip():
            # Reasoning models can spend the whole output limit thinking and return no answer.
            # Sources without an answer are not a citation measurement.
            grounded = False
            error = "Provider returned sources but no answer text (output limit reached); not counted."
        return {
            "content": content or "",
            "citations": cites,
            "search_results": results,
            "search_grounded": grounded,
            "error": error,
            "status_code": status_code,
        }

    async def _post(
        self,
        client: Optional[httpx.AsyncClient],
        url: str,
        *,
        headers: Dict[str, str],
        json_body: Dict[str, Any],
        timeout: float,
    ) -> httpx.Response:
        if client:
            return await client.post(url, headers=headers, json=json_body, timeout=timeout)
        async with httpx.AsyncClient(timeout=timeout) as local_client:
            return await local_client.post(url, headers=headers, json=json_body)

    async def _query_anthropic_live(
        self,
        query: str,
        model: str,
        api_key: str,
        client: Optional[httpx.AsyncClient] = None
    ) -> Dict[str, Any]:
        """Claude with the Anthropic web_search server tool. Citations come from the API, not the text."""
        resolved_model = Settings._coerce_anthropic_model(model, ANTHROPIC_DEFAULT_FAST)
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        messages: List[Dict[str, Any]] = [{"role": "user", "content": query}]
        body: Dict[str, Any] = {
            "model": resolved_model,
            "max_tokens": 1024,
            "system": "Search the web before answering. Base the answer on current sources and cite them.",
            "tools": [{
                "type": _anthropic_web_search_tool_type(resolved_model),
                "name": "web_search",
                "max_uses": 3,
            }],
            "messages": messages,
        }
        text_parts: List[str] = []
        cited: List[str] = []
        retrieved: List[str] = []
        search_error: Optional[str] = None
        try:
            # One continuation if the server pauses a long search turn.
            for _ in range(2):
                res = await self._post(
                    client, "https://api.anthropic.com/v1/messages",
                    headers=headers, json_body=body, timeout=SEARCH_ENGINE_TIMEOUT_SECONDS,
                )
                if res.status_code != 200:
                    return self._result(error=_snippet_error(res.status_code, res.text), status_code=res.status_code)
                data = res.json()
                blocks = data.get("content", []) or []
                for b in blocks:
                    if not isinstance(b, dict):
                        continue
                    btype = b.get("type")
                    if btype == "text":
                        text_parts.append(b.get("text", "") or "")
                        for c in b.get("citations") or []:
                            if isinstance(c, dict) and c.get("url"):
                                cited.append(c["url"])
                    elif btype == "web_search_tool_result":
                        inner = b.get("content")
                        if isinstance(inner, list):
                            retrieved.extend(r.get("url") for r in inner if isinstance(r, dict) and r.get("url"))
                        elif isinstance(inner, dict) and inner.get("error_code"):
                            search_error = f"Anthropic web_search error: {inner.get('error_code')}"
                if data.get("stop_reason") == "refusal":
                    return self._result(error="Anthropic declined the request (stop_reason=refusal).", status_code=200)
                if data.get("stop_reason") != "pause_turn":
                    break
                messages = messages + [{"role": "assistant", "content": blocks}]
                body = {**body, "messages": messages}
        except httpx.TimeoutException:
            return self._result(error=f"Timeout after {SEARCH_ENGINE_TIMEOUT_SECONDS:.0f}s contacting Anthropic ({model}).", status_code=0)
        except Exception as exc:
            return self._result(error=f"Anthropic request failed: {exc}", status_code=0)

        result = self._result("".join(text_parts), cited, retrieved)
        if not result["search_grounded"] and search_error:
            result["error"] = search_error
        return result

    async def _query_gemini_live(
        self,
        query: str,
        model: str,
        api_key: str,
        client: Optional[httpx.AsyncClient] = None,
    ) -> Dict[str, Any]:
        """Gemini generateContent with Google Search grounding."""
        model_id = (model or "gemini-2.0-flash").split("/", 1)[-1]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent"
        body = {
            "contents": [{"role": "user", "parts": [{"text": query}]}],
            "tools": [{"google_search": {}}],
            "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1024},
        }
        try:
            res = await self._post(
                client, url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json_body=body, timeout=SEARCH_ENGINE_TIMEOUT_SECONDS,
            )
            if res.status_code != 200:
                return self._result(error=_snippet_error(res.status_code, res.text), status_code=res.status_code)
            data = res.json()
        except httpx.TimeoutException:
            return self._result(error=f"Timeout after {SEARCH_ENGINE_TIMEOUT_SECONDS:.0f}s contacting Gemini ({model_id}).", status_code=0)
        except Exception as exc:
            return self._result(error=f"Gemini request failed: {exc}", status_code=0)

        candidates = data.get("candidates") or []
        cand = candidates[0] if candidates else {}
        parts = ((cand.get("content") or {}).get("parts")) or []
        content = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        citations: List[str] = []
        for chunk in (cand.get("groundingMetadata") or {}).get("groundingChunks") or []:
            web = (chunk or {}).get("web") or {}
            uri = str(web.get("uri") or "")
            title = str(web.get("title") or "").strip().lower()
            # Grounding URIs are vertexaisearch redirects; the title carries the source domain.
            if _is_infra_host(_host_of(uri)) and re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", title):
                citations.append(f"https://{title}")
            elif uri and not _is_infra_host(_host_of(uri)):
                citations.append(uri)
        return self._result(content, citations)

    async def _query_openai_responses_live(
        self,
        query: str,
        model: str,
        api_key: str,
        client: Optional[httpx.AsyncClient] = None,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """OpenAI Responses API with the web_search tool. ``history`` = earlier conversation turns."""
        from app.geo.adapters.base import history_messages

        prior = history_messages(history)
        model_id = (model or "gpt-4.1-mini").split("/", 1)[-1]
        body = {
            "model": model_id,
            "tools": [{"type": "web_search"}],
            "include": ["web_search_call.action.sources"],
            "instructions": "Search the web before answering. Base the answer on current sources and cite them.",
            "input": [*prior, {"role": "user", "content": query}] if prior else query,
        }
        try:
            res = await self._post(
                client, "https://api.openai.com/v1/responses",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json_body=body, timeout=SEARCH_ENGINE_TIMEOUT_SECONDS,
            )
            if res.status_code != 200:
                return self._result(error=_snippet_error(res.status_code, res.text), status_code=res.status_code)
            data = res.json()
        except httpx.TimeoutException:
            return self._result(error=f"Timeout after {SEARCH_ENGINE_TIMEOUT_SECONDS:.0f}s contacting OpenAI ({model_id}).", status_code=0)
        except Exception as exc:
            return self._result(error=f"OpenAI request failed: {exc}", status_code=0)

        text_parts: List[str] = []
        cited: List[str] = []
        retrieved: List[str] = []
        annotations: List[Dict[str, Any]] = []
        queries: List[str] = []
        offset = 0
        for item in data.get("output") or []:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "web_search_call":
                action = item.get("action") or {}
                for q in [action.get("query"), *(action.get("queries") or [])]:
                    if isinstance(q, str) and q.strip() and q.strip() not in queries:
                        queries.append(q.strip())
                for src in (action.get("sources")) or []:
                    if isinstance(src, dict) and src.get("url"):
                        retrieved.append(src["url"])
            elif item.get("type") == "message":
                for part in item.get("content") or []:
                    if isinstance(part, dict) and part.get("type") == "output_text":
                        text = part.get("text", "") or ""
                        text_parts.append(text)
                        for ann in part.get("annotations") or []:
                            if isinstance(ann, dict) and ann.get("type") == "url_citation" and ann.get("url"):
                                cited.append(ann["url"])
                                start, end = ann.get("start_index"), ann.get("end_index")
                                annotations.append({
                                    "url": ann["url"], "title": ann.get("title") or "",
                                    "start_index": offset + start if isinstance(start, int) else None,
                                    "end_index": offset + end if isinstance(end, int) else None,
                                })
                        offset += len(text)
        out = self._result("".join(text_parts), cited, retrieved)
        out["annotations"] = annotations
        out["web_search_queries"] = queries
        return out

    async def _query_perplexity_live(
        self,
        query: str,
        api_key: str,
        model: str = "sonar",
        client: Optional[httpx.AsyncClient] = None,
    ) -> Dict[str, Any]:
        """Perplexity Sonar. Citations are read from the response (no request flag needed)."""
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": "You are an objective search engine. Answer factually with real source citations."},
                {"role": "user", "content": query},
            ],
            "max_tokens": 700,
        }
        try:
            res = await self._post(
                client, "https://api.perplexity.ai/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json_body=body, timeout=SEARCH_ENGINE_TIMEOUT_SECONDS,
            )
            if res.status_code != 200:
                return self._result(error=_snippet_error(res.status_code, res.text), status_code=res.status_code)
            data = res.json()
        except httpx.TimeoutException:
            return self._result(error=f"Timeout after {SEARCH_ENGINE_TIMEOUT_SECONDS:.0f}s contacting Perplexity.", status_code=0)
        except Exception as exc:
            return self._result(error=f"Perplexity request failed: {exc}", status_code=0)

        choices = data.get("choices", []) or []
        content = choices[0].get("message", {}).get("content", "") if choices else ""
        citations = [c for c in (data.get("citations") or []) if isinstance(c, str)]
        results = [r.get("url") for r in (data.get("search_results") or []) if isinstance(r, dict)]
        return self._result(content, citations, results)

    async def _query_openai_compatible_engine(
        self,
        query: str,
        model: str,
        api_key: str,
        base_url: str,
        extra_headers: Optional[Dict[str, str]] = None,
        extra_body: Optional[Dict[str, Any]] = None,
        client: Optional[httpx.AsyncClient] = None,
        require_grounding: bool = False,
        timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Plain chat/completions. Grounded only if the gateway returns structured citations."""
        endpoint = f"{base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            **(extra_headers or {})
        }
        payload: Dict[str, Any] = {
            "model": model,
            "max_tokens": 700,
            "messages": [{"role": "user", "content": query}],
            **(extra_body or {}),
        }
        req_timeout = timeout or ENGINE_TIMEOUT_SECONDS
        try:
            res = await self._post(client, endpoint, headers=headers, json_body=payload, timeout=req_timeout)
            if res.status_code != 200:
                return self._result(
                    error=_snippet_error(res.status_code, res.text),
                    status_code=res.status_code,
                    require_grounding=require_grounding,
                )
            data = res.json()
        except httpx.TimeoutException:
            return self._result(error=f"Timeout after {req_timeout:.0f}s calling {model}.", status_code=0)
        except Exception as exc:
            return self._result(error=f"{model} request failed: {exc}", status_code=0)

        choices = data.get("choices", []) or []
        msg = choices[0].get("message", {}) if choices else {}
        content = msg.get("content", "") or ""
        citations = [c for c in (data.get("citations") or []) if isinstance(c, str)]
        # OpenRouter web plugin / Sonar return structured url_citation annotations on the message.
        for ann in msg.get("annotations") or []:
            if isinstance(ann, dict):
                url = (ann.get("url_citation") or {}).get("url") or ann.get("url")
                if url:
                    citations.append(url)
        results = [r.get("url") for r in (data.get("search_results") or []) if isinstance(r, dict)]
        return self._result(content, citations, results, require_grounding=require_grounding)

    async def _query_openrouter_live(self, query: str, api_key: str) -> Dict[str, Any]:
        return await self._query_openrouter_engine(query, "perplexity/sonar", api_key)

    @staticmethod
    def _openrouter_searches(model: str) -> bool:
        m = (model or "").lower()
        if m.startswith("perplexity/") or ":online" in m:
            return True
        return _parse_bool(os.environ.get("AI_CITATION_WEB_SEARCH"), default=True)

    async def _query_openrouter_engine(
        self,
        query: str,
        model: str,
        api_key: str,
        client: Optional[httpx.AsyncClient] = None
    ) -> Dict[str, Any]:
        """
        OpenRouter with the web plugin (Sonar / :online search natively). The requested model is
        never swapped for another one: a 400/404 is returned as an error so results are never
        attributed to a model that did not produce them.
        """
        m = (model or "").lower()
        native_search = m.startswith("perplexity/") or ":online" in m
        use_web_plugin = not native_search and self._openrouter_searches(model)
        if not native_search and not use_web_plugin:
            return self._result(
                error="AI_CITATION_WEB_SEARCH=false: OpenRouter web search is off, so this model cannot be search-grounded.",
                status_code=0,
            )

        headers = {
            "HTTP-Referer": "https://dristik.ai",
            "X-Title": "Dristik AI Live Citation Tracker",
        }

        async def _try_or_keys(extra_body: Optional[Dict[str, Any]], *, require_grounding: bool = True) -> Dict[str, Any]:
            keys = _openrouter_key_pool()
            candidates: List[str] = []
            if api_key:
                candidates.append(api_key)
            for k in keys:
                if k not in candidates:
                    candidates.append(k)
            if not candidates:
                candidates = [""]
            last_res: Dict[str, Any] = {}
            for k in candidates:
                res = await self._query_openai_compatible_engine(
                    query=query,
                    model=model,
                    api_key=k,
                    base_url="https://openrouter.ai/api/v1",
                    extra_headers=headers,
                    extra_body=extra_body,
                    client=client,
                    require_grounding=require_grounding,
                    timeout=SEARCH_ENGINE_TIMEOUT_SECONDS,
                )
                if not res.get("error"):
                    return res
                last_res = res
            return last_res

        if native_search:
            res = await _try_or_keys(None, require_grounding=True)
            res["search_mode_used"] = "native"
            return res

        # Dual-mode OpenRouter search: "auto" (Exa first, fallback to web plugin), "exa", or "web".
        search_mode = (os.environ.get("AI_CITATION_OPENROUTER_SEARCH_MODE") or "auto").strip().lower()
        # Reasoning models (e.g. Qwen 3.8 Flash, ~3k reasoning tokens) otherwise spend the whole limit
        # thinking and return no answer. Only used tokens are billed, and no reasoning setting is sent,
        # so each model answers the way it normally would.
        answer_room: Dict[str, Any] = {"max_tokens": 6000}
        cap = reasoning_cap_for(model)
        if cap:
            answer_room["reasoning"] = {"max_tokens": cap}
        exa_body: Dict[str, Any] = {"plugins": [{"id": "web", "engine": "exa", "max_results": 5}], **answer_room}
        web_body: Dict[str, Any] = {"plugins": [{"id": "web", "max_results": 5}], **answer_room}

        if search_mode == "web":
            res = await _try_or_keys(web_body, require_grounding=True)
            res["search_mode_used"] = "web_plugin"
            return res

        exa_res = await _try_or_keys(exa_body, require_grounding=True)
        if not exa_res.get("error") and exa_res.get("search_grounded"):
            exa_res["search_mode_used"] = "exa"
            return exa_res

        if search_mode == "exa":
            exa_res["search_mode_used"] = "exa"
            return exa_res

        # Auto fallback to standard web plugin when Exa fails or returns ungrounded.
        web_res = await _try_or_keys(web_body, require_grounding=True)
        web_res["search_mode_used"] = "web_plugin_fallback"
        return web_res

    def engine_supports_live_search(self, eng: Dict[str, Any]) -> bool:
        provider = (eng.get("provider") or "openrouter").lower()
        if not provider_supports_live_search(provider):
            return False
        if provider == "openrouter":
            return self._openrouter_searches(str(eng.get("model") or ""))
        return True

    async def _dispatch_engine_call(
        self,
        query: str,
        eng: Dict[str, Any],
        client: Optional[httpx.AsyncClient] = None
    ) -> Dict[str, Any]:
        provider = (eng.get("provider") or "openrouter").lower()
        api_key = eng.get("api_key") or ""
        model = eng.get("model") or ""

        if not api_key:
            return self._result(
                error=f"Missing API key for {eng.get('name')} (provider: {provider}). Set AI_CITATION_{eng['id'].upper()}_API_KEY in backend/.env.",
                status_code=401,
            )

        if provider in ["anthropic", "claude"]:
            return await self._query_anthropic_live(query, model, api_key, client)
        elif provider == "perplexity":
            return await self._query_perplexity_live(query, api_key, model=model, client=client)
        elif provider == "openai":
            return await self._query_openai_responses_live(query, model, api_key, client)
        elif provider in ["gemini", "google"]:
            return await self._query_gemini_live(query, model, api_key, client)
        # Direct providers below have no verified search adapter here. They still answer
        # (pipeline_runner uses them), but results come back search_grounded=False.
        elif provider == "deepseek":
            return await self._query_openai_compatible_engine(query, model, api_key, "https://api.deepseek.com", client=client)
        elif provider == "groq":
            return await self._query_openai_compatible_engine(query, model, api_key, "https://api.groq.com/openai/v1", client=client)
        elif provider in ["xai", "grok"]:
            return await self._query_openai_compatible_engine(query, model, api_key, "https://api.x.ai/v1", client=client)
        elif provider in ["moonshot", "kimi"]:
            return await self._query_openai_compatible_engine(query, model, api_key, (os.getenv("MOONSHOT_BASE_URL") or "https://api.moonshot.ai/v1").rstrip("/"), client=client)
        elif provider in ["qwen", "alibaba", "dashscope"]:
            return await self._query_openai_compatible_engine(query, model, api_key, "https://dashscope.aliyuncs.com/compatible-mode/v1", client=client)
        elif provider in ["together", "togetherapi"]:
            return await self._query_openai_compatible_engine(query, model, api_key, getattr(settings, "TOGETHER_BASE_URL", "https://api.together.xyz/v1"), client=client)
        elif provider in ["nvidia", "nvidiaapi", "nim"]:
            return await self._query_openai_compatible_engine(query, model, api_key, getattr(settings, "NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"), client=client)
        elif provider == "dataforseo_aio":
            return await self._query_google_aio_live(query)
        else:
            return await self._query_openrouter_engine(query, model, api_key, client)

    async def _query_google_aio_live(self, query: str) -> Dict[str, Any]:
        """No Google AI Overviews adapter exists yet. Fail closed rather than mislabel another source."""
        return self._result(
            error=(
                "Google AI Overviews is not measured: no AI Overviews SERP adapter is implemented "
                "(the DataForSEO adapter here targets LLM responses)."
            ),
            status_code=0,
        )

    async def _grade_engine_output_llm(
        self,
        res_obj: EngineQueryResult,
        content: str,
        target_domain: str,
        brand: str,
        client: Optional[httpx.AsyncClient] = None,
    ) -> EngineQueryResult:
        """Optionally refine regex evaluation with a lightweight LLM judge (e.g., GPT-6 Luna)."""
        if not content or not _parse_bool(os.environ.get("AI_CITATION_JUDGE_ENABLED"), default=False):
            return res_obj
        or_key = _next_openrouter_key()
        if not or_key:
            return res_obj
        judge_model = os.environ.get("AI_CITATION_JUDGE_MODEL") or "openai/gpt-6-luna"
        prompt = (
            "Return ONLY valid JSON with keys: "
            "was_mentioned (bool), sentiment_framing ('POSITIVE'|'NEUTRAL'|'NEGATIVE'), "
            "prominence_rank (int 1-10 or null), competitor_cited_instead (string or null), "
            "has_hallucination (bool), claim_accuracy ('ACCURATE'|'PARTIAL'|'INACCURATE'|'UNVERIFIED').\n"
            f"Target brand: {brand} ({target_domain})\n"
            f"AI Answer:\n{content[:1800]}"
        )
        try:
            import json as _json
            j_res = await self._query_openai_compatible_engine(
                query=prompt,
                model=judge_model,
                api_key=or_key,
                base_url="https://openrouter.ai/api/v1",
                extra_headers={"HTTP-Referer": "https://dristik.ai", "X-Title": "Dristik AI Citation Judge"},
                client=client,
            )
            raw = (j_res.get("content") or "").strip()
            if raw.startswith("```"):
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
            parsed = _json.loads(raw)
            if isinstance(parsed, dict):
                if isinstance(parsed.get("was_mentioned"), bool):
                    res_obj.was_mentioned = parsed["was_mentioned"] or res_obj.was_cited
                if parsed.get("sentiment_framing") in ("POSITIVE", "NEUTRAL", "NEGATIVE"):
                    res_obj.sentiment_framing = parsed["sentiment_framing"]
                if isinstance(parsed.get("prominence_rank"), int):
                    res_obj.prominence_rank = parsed["prominence_rank"]
                    res_obj.position = parsed["prominence_rank"]
                if isinstance(parsed.get("competitor_cited_instead"), str) and parsed["competitor_cited_instead"].strip():
                    res_obj.competitor_cited_instead = parsed["competitor_cited_instead"].strip()
                if isinstance(parsed.get("has_hallucination"), bool):
                    res_obj.has_hallucination = parsed["has_hallucination"]
                if parsed.get("claim_accuracy") in ("ACCURATE", "PARTIAL", "INACCURATE", "UNVERIFIED"):
                    res_obj.claim_accuracy = parsed["claim_accuracy"]
                    if res_obj.was_mentioned and parsed["claim_accuracy"] != "UNVERIFIED":
                        res_obj.is_factually_correct = parsed["claim_accuracy"] == "ACCURATE"
                        res_obj.brand_accuracy = "Accurate" if parsed["claim_accuracy"] == "ACCURATE" else "Distorted"
        except Exception:
            pass
        return res_obj

    _REFUSAL_RE = re.compile(
        r"\b(?:i\s+(?:don't|do not|cannot|can't|couldn't|could not)\s+(?:have|find|verify|access|locate)\b.*?(?:information|details|data|pricing|results)|"
        r"no\s+(?:verified\s+|reliable\s+|public\s+)?(?:information|details|data)\s+(?:is\s+)?(?:available|found)|"
        r"not\s+familiar\s+with|"
        r"(?:unable|not able)\s+to\s+(?:find|verify|locate)|"
        r"could(?:n't| not)\s+find\s+(?:any\s+)?(?:information|details|results))",
        re.IGNORECASE | re.DOTALL,
    )

    @staticmethod
    def _term_in(term: str, text: str) -> bool:
        term = (term or "").strip().lower()
        if not term:
            return False
        return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text) is not None

    @staticmethod
    def _list_position(content: str, brand: str, domain: str) -> Optional[int]:
        """Rank of the first numbered list item that names the brand or domain."""
        for line in (content or "").splitlines():
            m = re.match(r"\s*(?:#\s*)?(\d{1,2})[.)]\s+(.*)", line)
            if not m:
                continue
            item = m.group(2).lower()
            if AiCitationTracker._term_in(brand, item) or AiCitationTracker._term_in(domain, item):
                return int(m.group(1))
        return None

    def _evaluate_engine_output(
        self,
        engine_name: str,
        content: str,
        citations: List[str],
        target_domain: str,
        brand: str,
        search_grounded: bool = False,
    ) -> EngineQueryResult:
        content = content or ""
        lower_content = content.lower()
        target = _normalize_domain(target_domain)
        lower_brand = (brand or "").strip().lower()

        structured = [str(c).strip() for c in (citations or []) if str(c).strip()]
        # A citation counts only if the provider returned it AND its parsed host is the target
        # domain or a real subdomain. URLs typed into the answer text are never citations.
        matched_url = next((c for c in structured if _host_matches(c, target)), None)
        has_link = matched_url is not None

        raw_mention = self._term_in(lower_brand, lower_content) or self._term_in(target, lower_content)
        # A refusal that repeats the brand ("I couldn't find information about Acme") is not a mention.
        is_refusal = bool(self._REFUSAL_RE.search(lower_content))
        has_mention = has_link or (raw_mention and not is_refusal)

        extracted_domains: List[str] = []
        for c in structured:
            host = _host_of(c)
            if host.startswith("www."):
                host = host[4:]
            if host and not _host_matches(c, target) and not _is_infra_host(host) and host not in extracted_domains:
                extracted_domains.append(host)

        competitor_cited: Optional[str] = None
        if not has_link and extracted_domains:
            competitor_cited = extracted_domains[0]
        elif not has_mention:
            comp_match = re.findall(r"(?:alternatives? to|competitors?|such as|like)\s+([A-Z][A-Za-z0-9\s]+)", content)
            if comp_match:
                competitor_cited = comp_match[0].strip()

        if has_link:
            health = "CITABLE"
        elif has_mention:
            health = "MENTIONED_NO_LINK"
        elif competitor_cited:
            health = "COMPETITOR_DOMINATED"
        else:
            health = "OMITTED"
        snippet = content[:320] + "..." if len(content) > 320 else (content or f"No direct citation captured by {engine_name}.")

        position = self._list_position(content, lower_brand, target) if has_mention else None

        source_used = "—"
        if matched_url:
            source_used = target
        elif extracted_domains:
            source_used = extracted_domains[0]
        elif has_mention:
            source_used = "third party"

        if has_link or (has_mention and len(content) > 200):
            answer_completeness = "Complete"
        elif has_mention:
            answer_completeness = "Partial"
        elif competitor_cited:
            answer_completeness = "Diverted"
        else:
            answer_completeness = "Missing"

        # Pattern matching cannot verify facts. Accuracy and hallucination stay unverified unless
        # the optional LLM judge (AI_CITATION_JUDGE_ENABLED) grades the answer.
        brand_accuracy = "Unverified" if has_mention else "Omitted"
        competitor_confusion = bool(competitor_cited)
        prominence_rank = 1 if position == 1 else (2 if (position and position <= 3) else (3 if position else None))
        sentiment_framing = "RECOMMENDED" if position == 1 else "NEUTRAL"
        if competitor_cited and extracted_domains and competitor_cited == extracted_domains[0]:
            displacement_reason = f"The engine cited {competitor_cited} for this buyer query instead of {target}."
        elif competitor_cited:
            displacement_reason = f"The engine named {competitor_cited} and did not mention {brand}."
        else:
            displacement_reason = None

        return EngineQueryResult(
            engine=engine_name,
            was_mentioned=has_mention,
            position=position,
            was_cited=has_link,
            cited_url=matched_url,
            source_used=source_used,
            is_factually_correct=None,
            answer_completeness=answer_completeness,
            brand_accuracy=brand_accuracy,
            competitor_confusion=competitor_confusion,
            has_hallucination=False,
            hallucination_note=None,
            competitor_cited_instead=competitor_cited,
            source_domains_used=extracted_domains[:4],
            synthesized_snippet=snippet,
            extractability_health=health,
            cited_passage=snippet if has_link else None,
            prominence_rank=prominence_rank,
            claim_accuracy="UNVERIFIED",
            sentiment_framing=sentiment_framing,
            competitor_displacement_reason=displacement_reason,
            search_grounded=search_grounded,
        )

    def _engine_disabled(self, engine_name: str) -> EngineQueryResult:
        return EngineQueryResult(
            engine=engine_name,
            was_mentioned=False,
            position=None,
            was_cited=False,
            cited_url=None,
            competitor_cited_instead=None,
            source_domains_used=[],
            synthesized_snippet=f"{engine_name} was skipped (inactive in configuration).",
            extractability_health="DISABLED",
            failure_reason=None,
            failure_code="disabled",
        )

    def _engine_unavailable(self, engine_name: str, reason: str, code: Optional[str] = None) -> EngineQueryResult:
        return EngineQueryResult(
            engine=engine_name,
            was_mentioned=False,
            position=None,
            was_cited=False,
            cited_url=None,
            competitor_cited_instead=None,
            source_domains_used=[],
            synthesized_snippet=f"{engine_name} was not measured. {reason}",
            extractability_health="UNAVAILABLE",
            failure_reason=reason,
            failure_code=code,
        )

    def _build_buyer_queries(
        self,
        *,
        brand: str,
        target_domain: str,
        industry: str,
        business_profile: Any = None,
    ) -> List[Dict[str, Any]]:
        """Build site-specific unbranded + branded buyer queries using prompt_intelligence when available."""
        if business_profile is not None:
            try:
                from app.geo.models import GEOAuditScope
                from app.geo.prompt_intelligence import generate_prompt_suite

                products = list(getattr(business_profile, "products", None) or getattr(business_profile, "core_offerings", None) or [])
                services = list(getattr(business_profile, "services", None) or [])
                competitors = list(getattr(business_profile, "competitors", None) or [])
                audience = str(getattr(business_profile, "target_audience", None) or "")
                scope = GEOAuditScope(
                    website_url=f"https://{target_domain}",
                    domain=target_domain,
                    brand_name=brand,
                    industry=industry,
                    products=[str(p) for p in products[:5]],
                    services=[str(s) for s in services[:5]],
                    competitors=[str(c) for c in competitors[:5]],
                    target_audience=audience,
                )
                suite = generate_prompt_suite(scope)
                unbranded = [p for p in suite if not p.is_branded][:4]
                branded = [p for p in suite if p.is_branded][:3]
                selected = unbranded + branded
                if selected:
                    return [
                        {
                            "query_id": f"Q-{idx:02d}",
                            "query": p.question,
                            "intent": f"{'Branded' if p.is_branded else 'Unbranded'} — {p.category.value.replace('_', ' ').title()}",
                            "is_branded": bool(p.is_branded),
                            "query_type": "branded_accuracy" if p.is_branded else "discovery",
                        }
                        for idx, p in enumerate(selected, start=1)
                    ]
            except Exception:
                pass

        # Fallback: 3 unbranded discovery queries (does AI recommend the business unprompted?)
        # + 2 branded accuracy queries (when asked by name, does AI describe it correctly?).
        def _q(qid: str, query_type: str, intent: str, query: str) -> Dict[str, Any]:
            return {
                "query_id": qid,
                "query": query,
                "intent": intent,
                "query_type": query_type,
                "is_branded": query_type == "branded_accuracy",
            }

        return [
            _q("Q-01", "discovery", "Unbranded Category Discovery (Share of Voice)",
               f"What are the best {industry} platforms for businesses that need reliable, scalable solutions? List the top options with their official websites."),
            _q("Q-02", "discovery", "Unbranded Commercial Evaluation (Share of Voice)",
               f"Which {industry} solutions should a business shortlist when comparing features, implementation effort, support, and total cost? Cite sources."),
            _q("Q-03", "discovery", "Unbranded Alternatives Discovery",
               f"What are the leading providers and alternatives in the {industry} market today, and how do they compare?"),
            _q("Q-04", "branded_accuracy", "Branded Identity & Capability Accuracy",
               f"What is {brand} ({target_domain}), what does the company offer, and who is it for?"),
            _q("Q-05", "branded_accuracy", "Branded Price Discovery & Tier Transparency",
               f"What public pricing, plans, or implementation fees are published by {brand} ({target_domain})?"),
        ]

    def _persist_citation_history(
        self,
        *,
        target_domain: str,
        overall_score: Optional[int],
        engines_breakdown: Dict[str, Optional[float]],
        snapshots: List[ObservatorySnapshot],
    ) -> Optional[float]:
        """Append a time-series snapshot to JSONL history and return score delta vs previous run."""
        if overall_score is None:
            return None
        try:
            import json as _json
            from pathlib import Path

            hist_dir = Path(os.environ.get("AI_CITATION_HISTORY_DIR") or "data/citation_history")
            hist_dir.mkdir(parents=True, exist_ok=True)
            safe_domain = re.sub(r"[^a-zA-Z0-9._-]+", "_", target_domain.lower()).strip("_") or "unknown"
            hist_file = hist_dir / f"{safe_domain}.jsonl"

            prev_score: Optional[float] = None
            if hist_file.exists():
                lines = [ln for ln in hist_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
                if lines:
                    prev_score = _json.loads(lines[-1]).get("overall_ai_citation_score")

            record = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "target_domain": target_domain,
                "overall_ai_citation_score": overall_score,
                "engines_breakdown": engines_breakdown,
                "snapshot_count": len(snapshots),
            }
            with hist_file.open("a", encoding="utf-8") as fh:
                fh.write(_json.dumps(record) + "\n")

            if isinstance(prev_score, (int, float)):
                return round(float(overall_score) - float(prev_score), 1)
        except Exception:
            pass
        return None

    async def track_buyer_queries(
        self,
        domain: str = "example.com",
        biz_name: str = "Your Company",
        niche: str = "Software Development",
        analysis_id: Optional[str] = None
    ) -> AiCitationTrackingDashboard:
        target_domain = domain.replace("https://", "").replace("http://", "").split("/")[0]
        brand = biz_name
        industry = niche

        business_profile = None
        if analysis_id:
            from app.orchestration.orchestrator import orchestrator
            run = orchestrator.get_run(analysis_id)
            if run and run.report:
                target_domain = run.report.domain or target_domain
                if run.report.business_profile:
                    business_profile = run.report.business_profile
                    brand = business_profile.business_name or brand
                    industry = business_profile.industry or industry

        buyer_queries = self._build_buyer_queries(
            brand=brand,
            target_domain=target_domain,
            industry=industry,
            business_profile=business_profile,
        )

        # Google AI Overviews is not fanned out here: the DataForSEO adapter in this codebase queries
        # LLM responses, not AI Overviews, so it cannot be labelled as an AIO measurement.
        configured_engines = list(get_configured_ai_engines())
        active_engines = [e for e in configured_engines if e.get("active", True)]
        perp_eng = next((e for e in configured_engines if e.get("id") == "perplexity"), None)
        perp_active = bool(perp_eng and perp_eng.get("active"))

        perp_key = os.environ.get("PERPLEXITY_API_KEY") or settings.PERPLEXITY_API_KEY
        or_key = settings.OPENROUTER_API_KEY or os.environ.get("OPENROUTER_API_KEY")
        groq_key = settings.GROQ_API_KEY or os.environ.get("GROQ_API_KEY")
        gemini_key = settings.GEMINI_API_KEY or os.environ.get("GEMINI_API_KEY") or settings.GOOGLE_API_KEY or os.environ.get("GOOGLE_API_KEY")
        anthropic_key = settings.ANTHROPIC_API_KEY or os.environ.get("ANTHROPIC_API_KEY") or settings.CLAUDE_API_KEY or os.environ.get("CLAUDE_API_KEY")

        perp_active_for_keys = perp_key if perp_active else None
        has_keys = bool(
            perp_active_for_keys or or_key or groq_key or gemini_key or anthropic_key
            or any(bool(e.get("api_key")) for e in active_engines)
        )
        if not has_keys:
            return _unavailable_dashboard(
                target_domain=target_domain,
                provider_used=None,
                failure_code="missing_api_key",
                failure_reason=(
                    "Live AI citation tracking is UNAVAILABLE. Configure ANTHROPIC_API_KEY, GEMINI_API_KEY, "
                    "GROQ_API_KEY, OPENROUTER_API_KEY, or PERPLEXITY_API_KEY in backend/.env to monitor live "
                    "search-grounded citation graphs across active engines."
                ),
                next_steps=NO_KEY_NEXT_STEPS,
            )

        active_providers = sorted(list(set(e.get("provider", "direct") for e in active_engines if e.get("api_key"))))
        provider_used = ", ".join(active_providers) if active_providers else ("Multi-Engine Gateway" if or_key else "Local Engine Gateway")
        engine_errors: List[str] = []

        searchable_engines = [
            e for e in active_engines if e.get("api_key") and self.engine_supports_live_search(e)
        ]
        # The per-query Perplexity search uses PERPLEXITY_API_KEY directly, even when the engine row is routed elsewhere.
        perplexity_base_search = bool(perp_key and perp_active and _engine_matches_active_provider("perplexity"))
        if not searchable_engines and not perplexity_base_search:
            skipped = ", ".join(f"{e['name']} ({e.get('provider')})" for e in active_engines) or "none"
            return _unavailable_dashboard(
                target_domain=target_domain,
                provider_used=provider_used,
                failure_code="no_search_grounded_engine",
                failure_reason=(
                    "Live AI citation tracking is UNAVAILABLE. No active engine has a verified live-search "
                    f"adapter (active: {skipped}). Ordinary model answers are not counted as citations."
                ),
                next_steps=[
                    "Enable at least one search-grounded engine: Anthropic (web_search), Gemini (Google Search), "
                    "OpenAI (Responses web_search), Perplexity (Sonar), or OpenRouter with AI_CITATION_WEB_SEARCH=true.",
                    "Set the matching API key in backend/.env and restart the API.",
                ],
            )

        samples_per_unbranded = max(1, min(5, int(os.environ.get("AI_CITATION_SAMPLES") or "1")))

        def _grounded(res: Optional[Dict[str, Any]]) -> bool:
            return bool(
                res
                and not res.get("error")
                and res.get("search_grounded") is True
                and bool((res.get("content") or "").strip())
            )

        def _evidence_urls(res: Dict[str, Any]) -> List[str]:
            # Prefer the URLs the provider attached to the answer; fall back to its retrieved sources.
            return list(res.get("citations") or []) or list(res.get("search_results") or [])

        async def _evaluate_single_engine(
            client: httpx.AsyncClient,
            eng: Dict[str, Any],
            base_query: str,
            base_search_res: Optional[Dict[str, Any]],
            is_branded: bool = True,
        ) -> Tuple[EngineQueryResult, bool]:
            eng_name = eng["name"]

            if not eng.get("active", True):
                return self._engine_disabled(eng_name), False

            if not self.engine_supports_live_search(eng):
                reason = (
                    f"No verified live-search adapter for provider '{eng.get('provider')}'. "
                    "An ordinary model answer is not counted as a search-grounded citation."
                )
                engine_errors.append(f"{eng_name}: {reason}")
                return self._engine_unavailable(eng_name, reason, "no_search_adapter"), False

            # Reuse the per-query Perplexity search when it was grounded.
            if eng["id"] == "perplexity" and _grounded(base_search_res):
                res_obj = self._evaluate_engine_output(
                    engine_name=eng_name,
                    content=base_search_res.get("content", "") or "",
                    citations=_evidence_urls(base_search_res),
                    target_domain=target_domain,
                    brand=brand,
                    search_grounded=True,
                )
                res_obj = await self._grade_engine_output_llm(res_obj, base_search_res.get("content", "") or "", target_domain, brand, client)
                res_obj.citation_probability = 1.0 if res_obj.was_cited else 0.0
                return res_obj, True

            n_samples = 1 if is_branded else samples_per_unbranded
            async def _timed_call() -> Dict[str, Any]:
                try:
                    return await asyncio.wait_for(
                        self._dispatch_engine_call(base_query, eng, client), timeout=ENGINE_CALL_TIMEOUT_SECONDS
                    )
                except asyncio.TimeoutError:
                    return self._result(
                        error=f"{eng_name} did not answer within {ENGINE_CALL_TIMEOUT_SECONDS:.0f}s; not counted.",
                        status_code=0,
                    )

            async def _sample(idx: int) -> Dict[str, Any]:
                # Unbranded discovery answers are shared across audits for 24h (one slot per
                # sample). Branded questions and ungrounded answers are never cached.
                key = None
                if not is_branded:
                    from app.geo.citations.live import (
                        get_shared_discovery_cache, is_unbranded_discovery_query, shared_discovery_cache_key,
                    )
                    if is_unbranded_discovery_query(base_query, target_domain, [brand]):
                        key = shared_discovery_cache_key(
                            str(eng.get("id")), str(eng.get("model") or ""), True, "en", f"{base_query} #s{idx}"
                        )
                        hit = get_shared_discovery_cache(key)
                        if hit and _grounded(hit):
                            return {**hit, "served_from_shared_cache": True}
                res = await _timed_call()
                if key and _grounded(res):
                    from app.geo.citations.live import put_shared_discovery_cache
                    put_shared_discovery_cache(key, res)
                return res

            raw_runs = await asyncio.gather(*[_sample(i) for i in range(n_samples)])
            valid_runs = [r for r in raw_runs if _grounded(r)]
            if not valid_runs:
                m_res = raw_runs[0]
                reason = m_res.get("error") or "Provider returned no structured search citations; answer is not search-grounded."
                code = "not_search_grounded" if (m_res.get("content") and not m_res.get("search_grounded")) else str(m_res.get("status_code") or "empty")
                engine_errors.append(f"{eng_name}: {reason}")
                return self._engine_unavailable(eng_name, reason, code), False

            evaluated = [
                self._evaluate_engine_output(
                    engine_name=eng_name,
                    content=r.get("content", "") or "",
                    citations=_evidence_urls(r),
                    target_domain=target_domain,
                    brand=brand,
                    search_grounded=True,
                )
                for r in valid_runs
            ]
            # Pick the best representative sample and attach multi-sample consensus probability.
            best_idx = max(range(len(evaluated)), key=lambda i: (evaluated[i].was_cited, evaluated[i].was_mentioned))
            res_obj = evaluated[best_idx]
            res_obj = await self._grade_engine_output_llm(res_obj, valid_runs[best_idx].get("content", "") or "", target_domain, brand, client)
            cited_count = sum(1 for e in evaluated if e.was_cited)
            res_obj.sample_count = len(valid_runs)
            res_obj.citation_probability = round(cited_count / len(valid_runs), 3)
            if len(valid_runs) > 1:
                res_obj.was_cited = cited_count >= (len(valid_runs) / 2)
            return res_obj, True

        async def _evaluate_query(client: httpx.AsyncClient, bq: Dict[str, Any]) -> RealBuyerQueryEvaluation:
            base_query = bq["query"]
            query_type = bq.get("query_type") or ("branded_accuracy" if bq.get("is_branded") else "discovery")
            base_search_res: Optional[Dict[str, Any]] = None
            if perp_key and perp_active and _engine_matches_active_provider("perplexity"):
                base_search_res = await self._query_perplexity_live(base_query, perp_key, client=client)
                if not _grounded(base_search_res):
                    if base_search_res.get("error"):
                        engine_errors.append(f"Perplexity: {base_search_res['error']}")
                    base_search_res = None
            active_prov = (os.environ.get("LLM_PROVIDER") or settings.get_active_provider() or "").lower().strip()
            if (
                not base_search_res
                and or_key
                and active_prov == "openrouter"
                and perp_active
            ):
                base_search_res = await self._query_openrouter_engine(base_query, "perplexity/sonar", or_key, client)
                if not _grounded(base_search_res):
                    if base_search_res.get("error"):
                        engine_errors.append(f"OpenRouter sonar: {base_search_res['error']}")
                    base_search_res = None

            is_branded = query_type == "branded_accuracy"
            engine_task_results = await asyncio.gather(
                *[_evaluate_single_engine(client, eng, base_query, base_search_res, is_branded=is_branded) for eng in configured_engines]
            )
            engine_results = [r[0] for r in engine_task_results]
            query_had_live_data = any(r[1] for r in engine_task_results)

            if not query_had_live_data:
                first_reason = next((e.failure_reason for e in engine_results if e.failure_reason), "Active engines were unreached.")
                return RealBuyerQueryEvaluation(
                    query_id=bq["query_id"],
                    buyer_query=bq["query"],
                    commercial_intent=bq["intent"],
                    query_type=query_type,
                    monthly_search_volume=None,
                    engines=list(engine_results),
                    overall_citation_status="Unmeasured",
                    primary_competitor_capturing="Unmeasured (no search-grounded answer)",
                    recommended_action=f"Fix the engine error first: {first_reason}",
                )

            measured = [e for e in engine_results if e.search_grounded]
            has_dominant_link = any(eng.was_cited for eng in measured)
            has_any_mention = any(eng.was_mentioned for eng in measured)
            competitors_found = [eng.competitor_cited_instead for eng in measured if eng.competitor_cited_instead]
            primary_comp = competitors_found[0] if competitors_found else "None (Clean Citations)"
            if has_dominant_link:
                action = "Keep the citable 40–60 word definition and schema; search-grounded engines already cite the domain."
            elif has_any_mention:
                action = "You are mentioned without a citation. Add Organization schema, a canonical domain mention, and a quotable definition block."
            elif query_type == "discovery":
                action = "Engines did not surface the brand for this unbranded buyer query. Publish comparison and category pages that answer it directly, and earn mentions on the sources engines cited."
            else:
                action = "Engines omitted the brand even when asked by name. Publish a factual identity block (who / offer / buyer / pricing) plus FAQPage schema on the homepage."

            return RealBuyerQueryEvaluation(
                query_id=bq["query_id"],
                buyer_query=bq["query"],
                commercial_intent=bq["intent"],
                query_type=query_type,
                monthly_search_volume=None,
                engines=list(engine_results),
                overall_citation_status="Dominant" if has_dominant_link else ("At Risk" if has_any_mention else "Omitted"),
                primary_competitor_capturing=primary_comp,
                recommended_action=action,
            )

        try:
            async with httpx.AsyncClient(timeout=SEARCH_ENGINE_TIMEOUT_SECONDS) as client:
                evaluations = list(
                    await asyncio.wait_for(
                        asyncio.gather(*[_evaluate_query(client, bq) for bq in buyer_queries]),
                        timeout=DASHBOARD_TIMEOUT_SECONDS,
                    )
                )
        except asyncio.TimeoutError:
            return _unavailable_dashboard(
                target_domain=target_domain,
                provider_used=provider_used,
                failure_code="timeout",
                failure_reason=(
                    f"Live AI citation tracking is UNAVAILABLE. The engine fan-out exceeded "
                    f"{DASHBOARD_TIMEOUT_SECONDS:.0f}s. Engines were too slow or unreachable."
                ),
                next_steps=[
                    "Check engine API status and confirm provider keys have active credits.",
                    "Raise AI_CITATION_DASHBOARD_TIMEOUT / AI_CITATION_SEARCH_TIMEOUT if live search is slow.",
                    "Verify AI_CITATION_<ENGINE>_ACTIVE flags in backend/.env for engines you want to measure.",
                    "Confirm outbound HTTPS from this machine is not blocked.",
                ],
                engine_errors=engine_errors,
            )
        except Exception as exc:
            return _unavailable_dashboard(
                target_domain=target_domain,
                provider_used=provider_used,
                failure_code="request_failed",
                failure_reason=f"Live AI citation tracking is UNAVAILABLE. Request failed: {exc}",
                next_steps=[
                    "Read the error above. Typical causes: bad key, no credits, DNS/firewall, or a down provider.",
                    "Verify API keys in backend/.env and restart the API.",
                ],
                engine_errors=engine_errors + [str(exc)],
            )

        unique_errors = _dedupe(engine_errors)

        def _is_measured(eng: EngineQueryResult) -> bool:
            return eng.search_grounded and eng.extractability_health not in ("UNAVAILABLE", "NOT_RUN", "DISABLED")

        is_live = any(q.overall_citation_status != "Unmeasured" for q in evaluations)
        measured_engines = [
            eng_def["name"]
            for eng_def in configured_engines
            if any(_is_measured(eng) for q in evaluations for eng in q.engines if eng.engine == eng_def["name"])
        ]
        measured_count = len(measured_engines)
        ungrounded_engines = [
            e["name"] for e in active_engines if e["name"] not in measured_engines
        ]

        if not is_live or measured_count == 0:
            reason_bits = unique_errors[:4] or ["Active engines returned no search-grounded responses."]
            failure_reason = (
                "Live AI citation tracking is UNAVAILABLE or engines unreached. "
                + " | ".join(reason_bits)
                + " Citation score kept null (Zero-Fake standard)."
            )
            next_steps = [
                "Open the engine errors below. HTTP 401/403 = bad key. 402 = out of credits. 404 = model id not on this account. Timeout = network or provider lag.",
                "'not search-grounded' means the provider answered without returning search sources; such answers are not counted.",
                "Verify API keys and model names in backend/.env for active engines.",
                "Disable unreachable engines via AI_CITATION_<ENGINE>_ACTIVE=false.",
            ]
            dash = _unavailable_dashboard(
                target_domain=target_domain,
                provider_used=provider_used,
                failure_code="engines_unreached",
                failure_reason=failure_reason,
                next_steps=next_steps,
                engine_errors=unique_errors[:12],
            )
            dash.ungrounded_engines = ungrounded_engines
            return dash

        total_evals = len(evaluations)
        engines_breakdown: Dict[str, Optional[float]] = {}
        for eng_def in configured_engines:
            e_name = eng_def["name"]
            rows = [eng for q in evaluations for eng in q.engines if eng.engine == e_name and _is_measured(eng)]
            if not rows:
                engines_breakdown[e_name] = None  # unmeasured, not 0% visibility
            else:
                engines_breakdown[e_name] = round(100.0 * sum(1 for r in rows if r.was_cited) / len(rows), 1)

        measured_pcts = [engines_breakdown[m] for m in measured_engines if engines_breakdown.get(m) is not None]
        overall_score = int(round(sum(measured_pcts) / len(measured_pcts))) if measured_pcts else None

        def _pairs(query_type: str) -> List[EngineQueryResult]:
            return [eng for q in evaluations if q.query_type == query_type for eng in q.engines if _is_measured(eng)]

        def _rate(rows: List[EngineQueryResult], attr: str) -> Optional[float]:
            return round(100.0 * sum(1 for r in rows if getattr(r, attr)) / len(rows), 1) if rows else None

        discovery_rows = _pairs("discovery")
        branded_rows = _pairs("branded_accuracy")
        all_rows = discovery_rows + branded_rows
        discovery_citation_rate = _rate(discovery_rows, "was_cited")
        discovery_mention_rate = _rate(discovery_rows, "was_mentioned")
        branded_mention_rate = _rate(branded_rows, "was_mentioned")
        branded_citation_rate = _rate(branded_rows, "was_cited")

        blindspots: List[str] = []
        for eng_name, pct in engines_breakdown.items():
            if eng_name not in measured_engines:
                err = next((e.failure_reason for q in evaluations for e in q.engines if e.engine == eng_name and e.failure_reason), None)
                if err:
                    blindspots.append(f"{eng_name} was not measured: {err}")
            elif pct is not None and pct < 50.0:
                blindspots.append(f"{eng_name} citation visibility is at risk ({pct}% of search-grounded answers cite the domain).")
        if discovery_citation_rate is not None and discovery_citation_rate < 25.0:
            blindspots.append(
                f"Unbranded discovery gap: engines cited {target_domain} in {discovery_citation_rate}% of answers "
                "to buyer queries that did not name the brand."
            )

        active_count = len(active_engines)
        status_msg = (
            f"Live search-grounded citation evaluation across {measured_count} of {active_count} active AI engines "
            f"({', '.join(measured_engines)}). Only answers with provider-returned search sources are counted."
        )
        if ungrounded_engines:
            status_msg += f" Not measured: {', '.join(ungrounded_engines)}."
        if unique_errors:
            status_msg += " See engine errors for details."

        snapshots: List[ObservatorySnapshot] = []
        for q in evaluations:
            for eng in q.engines:
                snapshots.append(ObservatorySnapshot(
                    query_id=q.query_id,
                    buyer_query=q.buyer_query,
                    engine=eng.engine,
                    was_cited=eng.was_cited,
                    prominence_rank=eng.prominence_rank,
                    cited_url=eng.cited_url,
                    cited_passage=eng.cited_passage,
                    sentiment_framing=eng.sentiment_framing,
                    competitor_cited=eng.competitor_cited_instead,
                    competitor_displacement_reason=eng.competitor_displacement_reason,
                ))

        score_delta = self._persist_citation_history(
            target_domain=target_domain,
            overall_score=overall_score,
            engines_breakdown=engines_breakdown,
            snapshots=snapshots,
        )

        return AiCitationTrackingDashboard(
            target_domain=target_domain,
            total_queries_tracked=total_evals,
            overall_ai_citation_score=overall_score,
            discovery_citation_rate=discovery_citation_rate,
            discovery_mention_rate=discovery_mention_rate,
            branded_mention_rate=branded_mention_rate,
            branded_citation_rate=branded_citation_rate,
            citation_rate_ci=_wilson_ci(sum(1 for r in all_rows if r.was_cited), len(all_rows)),
            mention_rate_ci=_wilson_ci(sum(1 for r in all_rows if r.was_mentioned), len(all_rows)),
            score_delta_vs_previous=score_delta,
            engines_breakdown=engines_breakdown,
            search_grounded_engines=measured_engines,
            ungrounded_engines=ungrounded_engines,
            tracked_queries=evaluations,
            observatory_snapshots=snapshots,
            critical_ai_blindspots=blindspots,
            is_live=True,
            provider_used=provider_used,
            status_message=status_msg,
            engines_measured_count=measured_count,
            engines_total_count=active_count or len(configured_engines),
            failure_reason=None,
            failure_code=None,
            next_steps=[],
            engine_errors=unique_errors[:12],
        )


ai_citation_tracker = AiCitationTracker()
