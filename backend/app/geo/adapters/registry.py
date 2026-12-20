"""Engine Adapter Registry.

Dynamically resolves and provisions configured live engine adapters from
settings, environment variables, and per-tenant encrypted provider connections,
and builds the dynamic provider capability matrix.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.geo.adapters.base import BaseGeoEngineAdapter
from app.geo.adapters.brightdata import BrightDataConsumerAdapter, PROVIDER_DEFAULTS as BRIGHTDATA_PROVIDERS
from app.geo.adapters.claude import ClaudeAdapter
from app.geo.adapters.copilot import CopilotAdapter
from app.geo.adapters.dataforseo import DataForSeoAiAdapter, ENGINE_MAPPINGS as DATAFORSEO_AI_ENGINES
from app.geo.adapters.deepseek import DeepSeekAdapter
from app.geo.adapters.gemini import GeminiAdapter
from app.geo.adapters.google_ai_overview import GoogleAiOverviewAdapter
from app.geo.adapters.grok import GrokAdapter
from app.geo.adapters.groq import GroqAdapter
from app.geo.adapters.mistral import MistralAdapter
from app.geo.adapters.openai_search import OpenAISearchAdapter
from app.geo.adapters.perplexity import PerplexityAdapter
from app.geo.adapters.qwen import QwenAdapter



def _model(*names: str) -> str:
    """First configured model setting; never a hardcoded, possibly retired id."""
    import os
    from app.core.config import settings
    for name in names:
        value = (getattr(settings, name, None) or os.getenv(name) or "").strip()
        if value:
            return value
    return ""


def _anthropic_model() -> str:
    from app.core.config import ANTHROPIC_DEFAULT_FAST, Settings
    configured = _model("AI_CITATION_CLAUDE_MODEL", "ANTHROPIC_MODEL")
    return Settings._coerce_anthropic_model(configured, ANTHROPIC_DEFAULT_FAST)


def _groq_model() -> str:
    from app.core.config import GROQ_DEFAULT_FAST, Settings
    configured = _model("AI_CITATION_LLAMA_MODEL", "GROQ_MODEL")
    return Settings._coerce_groq_model(configured, GROQ_DEFAULT_FAST)

def _adapter_from_configured_engine(eng: Dict[str, Any]) -> Optional[BaseGeoEngineAdapter]:
    provider = (eng.get("provider") or "").lower()
    api_key = eng.get("api_key") or ""
    model = eng.get("model") or ""
    eid = eng.get("id") or ""
    name = eng.get("name") or eid
    if provider in ("openrouter", "together", "togetherapi", "nvidia", "nvidiaapi", "nim"):
        if provider == "openrouter":
            base = "https://openrouter.ai/api/v1"
            headers = {
                "HTTP-Referer": getattr(settings, "OPENROUTER_SITE_URL", None) or "https://dristik.ai",
                "X-Title": getattr(settings, "OPENROUTER_SITE_NAME", None) or "Dristik AI",
            }
        elif provider in ("nvidia", "nvidiaapi", "nim"):
            base = getattr(settings, "NVIDIA_BASE_URL", None) or "https://integrate.api.nvidia.com/v1"
            headers = {}
        else:
            base = getattr(settings, "TOGETHER_BASE_URL", None) or "https://api.together.xyz/v1"
            headers = {}
        return OpenAISearchAdapter(
            api_key=api_key,
            model=model,
            base_url=base,
            extra_headers=headers,
            engine_id=eid,
            display_name=name,
        )
    return None


def _configured_live_adapters() -> List[BaseGeoEngineAdapter]:
    from app.geo.citations.tracker import get_configured_ai_engines

    adapters: List[BaseGeoEngineAdapter] = []
    for eng in get_configured_ai_engines():
        if not eng.get("active") or not eng.get("api_key"):
            continue
        if (eng.get("provider") or "").lower() not in ("openrouter", "together", "togetherapi", "nvidia", "nvidiaapi", "nim"):
            continue
        adapter = _adapter_from_configured_engine(eng)
        if adapter and adapter.is_configured():
            adapters.append(adapter)
    return adapters


def build_adapter_with_secret(
    engine_id: str,
    api_key: str = "",
    model: str = "",
    endpoint_url: str = "",
) -> Optional[BaseGeoEngineAdapter]:
    eid = engine_id.lower().strip()
    if eid in ("perplexity", "sonar"):
        return PerplexityAdapter(api_key=api_key, model=model or "sonar")
    if eid in ("chatgpt", "openai"):
        return OpenAISearchAdapter(api_key=api_key, model=model or "gpt-4o-mini")
    if eid in ("gemini", "google"):
        return GeminiAdapter(api_key=api_key, model=model or _model("AI_CITATION_GEMINI_MODEL", "GEMINI_MODEL_FAST", "GEMINI_MODEL") or "gemini-2.5-flash")
    if eid in ("claude", "anthropic"):
        return ClaudeAdapter(api_key=api_key, model=model or _anthropic_model())
    if eid in ("grok", "xai"):
        return GrokAdapter(api_key=api_key, model=model or _model("AI_CITATION_GROK_MODEL", "XAI_MODEL", "GROK_MODEL") or GrokAdapter.default_model)
    if eid == "deepseek":
        return DeepSeekAdapter(api_key=api_key, model=model or "deepseek-chat")
    if eid == "mistral":
        return MistralAdapter(api_key=api_key, model=model or _model("AI_CITATION_MISTRAL_MODEL", "MISTRAL_MODEL") or MistralAdapter.default_model)
    if eid == "qwen":
        return QwenAdapter(api_key=api_key, model=model or _model("AI_CITATION_QWEN_MODEL", "QWEN_MODEL") or QwenAdapter.default_model)
    if eid in ("copilot", "microsoft_copilot"):
        return CopilotAdapter(api_key=api_key, model=model or "copilot-enterprise", endpoint_url=endpoint_url)
    if eid in ("groq", "llama"):
        return GroqAdapter(api_key=api_key, model=model or _groq_model())
    if eid in ("google_ai_overview", "ai_overview", "aio"):
        return GoogleAiOverviewAdapter(login=api_key, password=endpoint_url)
    if eid in ("dataforseo_ai", "dataforseo") or eid in DATAFORSEO_AI_ENGINES:
        target = DATAFORSEO_AI_ENGINES.get(eid, {}).get("default_engine", model or "chatgpt")
        return DataForSeoAiAdapter(login=api_key, password=endpoint_url, model=target, engine_id=eid)
    return None


def _should_route_via_dataforseo(eid: str) -> bool:
    mode = (
        os.environ.get("GEO_AI_ROUTING_PROVIDER")
        or getattr(settings, "GEO_AI_ROUTING_PROVIDER", "auto")
        or "auto"
    ).lower().strip()
    dfs_login = os.environ.get("DATAFORSEO_LOGIN") or getattr(settings, "DATAFORSEO_LOGIN", "") or ""
    dfs_pwd = os.environ.get("DATAFORSEO_PASSWORD") or getattr(settings, "DATAFORSEO_PASSWORD", "") or ""
    if not (dfs_login and dfs_pwd):
        return False
    if mode == "dataforseo":
        return eid in ("chatgpt", "openai", "perplexity", "sonar", "gemini", "google", "claude", "anthropic")
    if mode == "auto":
        if eid in ("perplexity", "sonar"):
            return not bool(
                os.environ.get("AI_CITATION_PERPLEXITY_API_KEY")
                or os.environ.get("PERPLEXITY_API_KEY")
                or getattr(settings, "PERPLEXITY_API_KEY", "")
            )
        if eid in ("chatgpt", "openai"):
            return not bool(
                os.environ.get("AI_CITATION_CHATGPT_API_KEY")
                or os.environ.get("OPENAI_API_KEY")
                or getattr(settings, "OPENAI_API_KEY", "")
            )
        if eid in ("gemini", "google"):
            return not bool(
                os.environ.get("AI_CITATION_GEMINI_API_KEY")
                or os.environ.get("GEMINI_API_KEY")
                or getattr(settings, "GEMINI_API_KEY", "")
                or getattr(settings, "GOOGLE_API_KEY", "")
            )
        if eid in ("claude", "anthropic"):
            return not bool(
                os.environ.get("AI_CITATION_CLAUDE_API_KEY")
                or os.environ.get("ANTHROPIC_API_KEY")
                or os.environ.get("CLAUDE_API_KEY")
                or getattr(settings, "ANTHROPIC_API_KEY", "")
            )
    return False


def get_adapter(engine_id: str) -> Optional[BaseGeoEngineAdapter]:
    """Resolves an adapter by ID with keys from settings/env."""
    eid = engine_id.lower().strip()
    for adapter in _configured_live_adapters():
        if adapter.engine_id == eid:
            return adapter

    if _should_route_via_dataforseo(eid):
        target = (
            "chatgpt"
            if eid in ("chatgpt", "openai")
            else "perplexity"
            if eid in ("perplexity", "sonar")
            else "gemini"
            if eid in ("gemini", "google")
            else "claude"
        )
        login = os.environ.get("DATAFORSEO_LOGIN") or getattr(settings, "DATAFORSEO_LOGIN", "") or ""
        pwd = os.environ.get("DATAFORSEO_PASSWORD") or getattr(settings, "DATAFORSEO_PASSWORD", "") or ""
        return DataForSeoAiAdapter(login=login, password=pwd, model=target, engine_id=eid)

    if eid in ["perplexity", "sonar"]:
        key = (
            os.environ.get("AI_CITATION_PERPLEXITY_API_KEY")
            or os.environ.get("PERPLEXITY_API_KEY")
            or getattr(settings, "PERPLEXITY_API_KEY", "")
            or ""
        )
        model = os.environ.get("AI_CITATION_PERPLEXITY_MODEL") or "sonar"
        return PerplexityAdapter(api_key=key, model=model)

    if eid in ["chatgpt", "openai"]:
        key = (
            os.environ.get("AI_CITATION_CHATGPT_API_KEY")
            or os.environ.get("OPENAI_API_KEY")
            or getattr(settings, "OPENAI_API_KEY", "")
            or ""
        )
        model = (
            os.environ.get("AI_CITATION_CHATGPT_MODEL")
            or os.environ.get("OPENAI_SEARCH_MODEL")
            or getattr(settings, "OPENAI_SEARCH_MODEL", None)
            or "openai/gpt-oss-20b"
        )
        return OpenAISearchAdapter(api_key=key, model=model)

    if eid in ["gemini", "google"]:
        key = (
            os.environ.get("AI_CITATION_GEMINI_API_KEY")
            or os.environ.get("GEMINI_API_KEY")
            or getattr(settings, "GEMINI_API_KEY", "")
            or getattr(settings, "GOOGLE_API_KEY", "")
            or ""
        )
        model = os.environ.get("AI_CITATION_GEMINI_MODEL") or "gemini-2.0-flash"
        return GeminiAdapter(api_key=key, model=model)

    if eid in ["claude", "anthropic"]:
        key = (
            os.environ.get("AI_CITATION_CLAUDE_API_KEY")
            or os.environ.get("ANTHROPIC_API_KEY")
            or os.environ.get("CLAUDE_API_KEY")
            or getattr(settings, "ANTHROPIC_API_KEY", "")
            or getattr(settings, "CLAUDE_API_KEY", "")
            or ""
        )
        model = (
            os.environ.get("AI_CITATION_CLAUDE_MODEL")
            or os.environ.get("ANTHROPIC_SEARCH_MODEL")
            or getattr(settings, "ANTHROPIC_SEARCH_MODEL", None)
            or "claude-3-5-haiku-20241022"
        )
        return ClaudeAdapter(api_key=key, model=model)

    if eid in ["grok", "xai"]:
        key = os.environ.get("XAI_API_KEY") or getattr(settings, "XAI_API_KEY", "") or ""
        model = os.environ.get("AI_CITATION_GROK_MODEL") or "grok-2-latest"
        return GrokAdapter(api_key=key, model=model)

    if eid == "deepseek":
        key = os.environ.get("DEEPSEEK_API_KEY") or getattr(settings, "DEEPSEEK_API_KEY", "") or ""
        model = os.environ.get("AI_CITATION_DEEPSEEK_MODEL") or "deepseek-chat"
        return DeepSeekAdapter(api_key=key, model=model)

    if eid == "mistral":
        key = (
            os.environ.get("AI_CITATION_MISTRAL_API_KEY")
            or os.environ.get("MISTRAL_API_KEY")
            or getattr(settings, "MISTRAL_API_KEY", "")
            or ""
        )
        model = os.environ.get("AI_CITATION_MISTRAL_MODEL") or os.environ.get("MISTRAL_MODEL") or MistralAdapter.default_model
        return MistralAdapter(api_key=key, model=model)

    if eid == "qwen":
        key = (
            os.environ.get("AI_CITATION_QWEN_API_KEY")
            or os.environ.get("QWEN_API_KEY")
            or os.environ.get("DASHSCOPE_API_KEY")
            or getattr(settings, "QWEN_API_KEY", "")
            or getattr(settings, "DASHSCOPE_API_KEY", "")
            or ""
        )
        if key:
            model = os.environ.get("AI_CITATION_QWEN_MODEL") or os.environ.get("QWEN_MODEL") or QwenAdapter.default_model
            return QwenAdapter(api_key=key, model=model)
        or_key = os.environ.get("OPENROUTER_API_KEY") or getattr(settings, "OPENROUTER_API_KEY", "") or ""
        if or_key:
            return QwenAdapter(
                api_key=or_key,
                model=os.environ.get("AI_CITATION_QWEN_MODEL") or "qwen/qwen3.8-flash",
                api_url="https://openrouter.ai/api/v1/chat/completions",
                extra_headers={
                    "HTTP-Referer": getattr(settings, "OPENROUTER_SITE_URL", None) or "https://dristik.ai",
                    "X-Title": getattr(settings, "OPENROUTER_SITE_NAME", None) or "Dristik AI",
                },
            )
        return QwenAdapter(api_key="", model=QwenAdapter.default_model)

    if eid in ["copilot", "microsoft_copilot"]:
        key = os.environ.get("COPILOT_API_KEY") or ""
        endpoint = os.environ.get("COPILOT_ENDPOINT_URL") or ""
        return CopilotAdapter(api_key=key, endpoint_url=endpoint)

    if eid in ["groq", "llama"]:
        key = (
            os.environ.get("AI_CITATION_LLAMA_API_KEY")
            or os.environ.get("GROQ_API_KEY")
            or getattr(settings, "GROQ_API_KEY", "")
            or ""
        )
        model = os.environ.get("AI_CITATION_LLAMA_MODEL") or "llama-3.3-70b-versatile"
        return GroqAdapter(api_key=key, model=model)

    if eid in BRIGHTDATA_PROVIDERS:
        key = os.environ.get("BRIGHT_DATA_KEY") or getattr(settings, "BRIGHT_DATA_KEY", "") or ""
        return BrightDataConsumerAdapter(provider_id=eid, api_key=key)

    if eid in ("google_ai_overview", "ai_overview", "aio"):
        return GoogleAiOverviewAdapter(
            login=os.environ.get("DATAFORSEO_LOGIN") or getattr(settings, "DATAFORSEO_LOGIN", "") or "",
            password=os.environ.get("DATAFORSEO_PASSWORD") or getattr(settings, "DATAFORSEO_PASSWORD", "") or "",
        )
    if eid in ("dataforseo_ai", "dataforseo") or eid in DATAFORSEO_AI_ENGINES:
        target = DATAFORSEO_AI_ENGINES.get(eid, {}).get("default_engine", "chatgpt")
        login = os.environ.get("DATAFORSEO_LOGIN") or getattr(settings, "DATAFORSEO_LOGIN", "") or ""
        pwd = os.environ.get("DATAFORSEO_PASSWORD") or getattr(settings, "DATAFORSEO_PASSWORD", "") or ""
        return DataForSeoAiAdapter(login=login, password=pwd, model=target, engine_id=eid)

    return None


def get_available_adapters() -> List[BaseGeoEngineAdapter]:
    """Returns configured live adapters."""
    gateway = _configured_live_adapters()
    if gateway:
        return gateway
    all_adapters = [
        get_adapter("chatgpt"),
        get_adapter("gemini"),
        get_adapter("claude"),
        get_adapter("grok"),
        get_adapter("deepseek"),
        get_adapter("mistral"),
        get_adapter("qwen"),
        get_adapter("copilot"),
        get_adapter("groq"),
    ]
    perp_active = os.environ.get("AI_CITATION_PERPLEXITY_ACTIVE", "false").lower() in ("true", "1", "yes")
    if perp_active or os.environ.get("PERPLEXITY_API_KEY"):
        all_adapters.append(get_adapter("perplexity"))
    if os.environ.get("BRIGHT_DATA_KEY") or getattr(settings, "BRIGHT_DATA_KEY", None):
        for bd_id in BRIGHTDATA_PROVIDERS:
            all_adapters.append(get_adapter(bd_id))
    if (os.environ.get("DATAFORSEO_LOGIN") and os.environ.get("DATAFORSEO_PASSWORD")) or (
        getattr(settings, "DATAFORSEO_LOGIN", None) and getattr(settings, "DATAFORSEO_PASSWORD", None)
    ):
        all_adapters.append(get_adapter("dataforseo_ai"))
    return [a for a in all_adapters if a and a.is_configured()]


def get_configured_adapters(org_id: Optional[str] = None) -> List[BaseGeoEngineAdapter]:
    """Configured live adapters for an organization (platform credentials; the org id is reserved
    for per-tenant connections)."""
    return get_available_adapters()


def get_all_adapters() -> List[BaseGeoEngineAdapter]:
    """Returns all supported engine adapters (configured or not)."""
    return [
        a
        for a in [
            get_adapter("chatgpt"),
            get_adapter("gemini"),
            get_adapter("claude"),
            get_adapter("perplexity"),
            get_adapter("grok"),
            get_adapter("copilot"),
            get_adapter("deepseek"),
            get_adapter("mistral"),
            get_adapter("qwen"),
            get_adapter("groq"),
            get_adapter("dataforseo_ai"),
        ]
        if a
    ]


def get_provider_capability_matrix() -> List[Dict[str, Any]]:
    """Dynamically assemble the provider capability matrix from adapter declarations."""
    return [adapter.get_capabilities().model_dump() for adapter in get_all_adapters()]
