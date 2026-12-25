"""
Dristik AI Configuration
Loads settings from environment variables with validation.
"""
import os
from pathlib import Path
from typing import Any, Optional, List, Dict
# Attempt to import load_dotenv; if unavailable, define a no-op fallback
try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    def load_dotenv(*args, **kwargs):
        """Fallback dummy load_dotenv when python-dotenv is not installed.
        This ensures the configuration module can be imported without
        raising an ImportError. Environment variables can still be set
        manually or via other means.
        """
        return None
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, field_validator

import sys

# Test isolation: under pytest, the developer's real backend/.env (live provider keys, model
# overrides, OAuth URLs) must not leak into tests. It made "unconfigured" tests see configured
# providers and printed real keys in assertion output. Opt back in with DRISTIK_TESTS_USE_DOTENV=1.
_UNDER_PYTEST = "pytest" in sys.modules and os.environ.get("DRISTIK_TESTS_USE_DOTENV") != "1"

# Ensure backend/.env variables are populated into os.environ for os.environ.get calls
_backend_root = Path(__file__).resolve().parent.parent.parent
if not _UNDER_PYTEST:
    for _candidate in (_backend_root / ".env", Path(".env").resolve(), Path("backend/.env").resolve()):
        if _candidate.is_file():
            load_dotenv(dotenv_path=_candidate, override=False)
            break

# Single data root: backend/data (env DATA_DIR overrides, e.g. /app/data in Docker).
# Never use cwd-relative "data/..." paths; they spawn a data folder per launch dir.
if _UNDER_PYTEST and not os.environ.get("DATA_DIR"):
    # Tests must never read or write the developer's real backend/data (1+ GB of audits,
    # identities and connector credentials). Each pytest process gets a fresh data root.
    import tempfile as _tempfile

    os.environ["DATA_DIR"] = _tempfile.mkdtemp(prefix="dristik-test-data-")
DATA_DIR = Path(os.environ.get("DATA_DIR") or _backend_root / "data").resolve()


def data_path(*parts: str) -> str:
    return str(DATA_DIR.joinpath(*parts))


# Live Anthropic IDs (Claude 3 Haiku / 3.5 Sonnet were retired in 2026).
ANTHROPIC_DEFAULT_FAST = "claude-haiku-4-5-20251001"
ANTHROPIC_DEFAULT_REASONING = "claude-sonnet-4-6"
ANTHROPIC_FALLBACK_MODEL = "claude-sonnet-4-6"
# Groq shut down llama-3.1-8b-instant and llama-3.3-70b-versatile for free/dev
# tiers on 2026-08-16. Live replacements are openai/gpt-oss-* and qwen/qwen3.6-27b.
GROQ_DEFAULT_FAST = "openai/gpt-oss-20b"
GROQ_DEFAULT_REASONING = "openai/gpt-oss-120b"
_GROQ_LIVE_PREFIXES = ("openai/gpt-oss-", "qwen/qwen")
_GROQ_RETIRED_MODELS = {
    "llama-3.1-8b-instant": GROQ_DEFAULT_FAST,
    "llama-3.3-70b-versatile": GROQ_DEFAULT_REASONING,
    "llama3-8b-8192": GROQ_DEFAULT_FAST,
    "llama3-70b-8192": GROQ_DEFAULT_REASONING,
    "gemma2-9b-it": GROQ_DEFAULT_FAST,
    "mixtral-8x7b-32768": GROQ_DEFAULT_REASONING,
    "qwen/qwen3-32b": GROQ_DEFAULT_REASONING,
    "qwen-qwq-32b": GROQ_DEFAULT_REASONING,
    "meta-llama/llama-4-scout-17b-16e-instruct": GROQ_DEFAULT_REASONING,
    "meta-llama/llama-4-maverick-17b-128e-instruct": GROQ_DEFAULT_REASONING,
}
_ANTHROPIC_RETIRED_MODELS = {
    "claude-3-haiku-20240307": ANTHROPIC_DEFAULT_FAST,
    "claude-3-haiku": ANTHROPIC_DEFAULT_FAST,
    "claude-3-5-haiku-20241022": ANTHROPIC_DEFAULT_FAST,
    "claude-3-5-haiku-latest": ANTHROPIC_DEFAULT_FAST,
    "claude-3-5-haiku": ANTHROPIC_DEFAULT_FAST,
    "claude-3-5-sonnet-20241022": ANTHROPIC_DEFAULT_REASONING,
    "claude-3-5-sonnet-20240620": ANTHROPIC_DEFAULT_REASONING,
    "claude-3-5-sonnet-latest": ANTHROPIC_DEFAULT_REASONING,
    "claude-3-5-sonnet": ANTHROPIC_DEFAULT_REASONING,
    "claude-3-7-sonnet-20250219": ANTHROPIC_DEFAULT_REASONING,
    "claude-3-7-sonnet-latest": ANTHROPIC_DEFAULT_REASONING,
    "claude-3-sonnet-20240229": ANTHROPIC_DEFAULT_REASONING,
    "claude-sonnet-4-20250514": ANTHROPIC_DEFAULT_REASONING,
    "claude-3-opus-20240229": "claude-opus-4-6",
    "claude-opus-4-20250514": "claude-opus-4-6",
}


class Settings(BaseSettings):
    # App Settings
    APP_NAME: str = "Dristik AI"
    APP_VERSION: str = "2.0.0"
    ENVIRONMENT: str = "development"
    # Development/test convenience only; production startup validation rejects DEBUG=True.
    DEBUG: bool = True
    # Enterprise publication guard: blocks false CERTIFIED / PASSED on unmeasured checks
    REPORT_PUBLICATION_GUARD: bool = Field(default=True, description="Guard against publishing unverified or contradictory audit deliverables")
    # Number of reverse proxies whose X-Forwarded-For hops may be trusted.
    # Zero means the socket address is the client. A browser cannot raise this.
    TRUSTED_PROXY_HOPS: int = Field(default=0, ge=0, le=5)
    PORT: int = 8000
    HOST: str = "0.0.0.0"
    
    # Multi-Provider LLM Gateway Configuration
    # Supported providers: "auto" | "anthropic" | "gemini" | "groq" | "openrouter" | "together" | "nvidia"
    LLM_PROVIDER: str = Field(default="auto", description="Active LLM Provider: auto | anthropic | gemini | groq | openrouter | together | nvidia")
    
    # Provider-Specific API Keys
    ANTHROPIC_API_KEY: Optional[str] = Field(default=None, description="Anthropic API Key (Claude)")
    CLAUDE_API_KEY: Optional[str] = Field(default=None, description="Alternative alias for Anthropic API Key")
    GEMINI_API_KEY: Optional[str] = Field(default=None, description="Google Gemini API Key (AI Studio)")
    GOOGLE_API_KEY: Optional[str] = Field(default=None, description="Alternative alias for Gemini API Key")
    GROQ_API_KEY: Optional[str] = Field(default=None, description="Groq API Key (Free tier available)")
    OPENROUTER_API_KEY: Optional[str] = Field(default=None, description="OpenRouter API Key (Multi-model aggregator)")
    OPENROUTER_API_KEY2: Optional[str] = Field(default=None, description="Additional OpenRouter API Key for round-robin")
    OPENROUTER_API_KEY3: Optional[str] = Field(default=None, description="Additional OpenRouter API Key for round-robin")
    OPENROUTER_API_KEYS: Optional[str] = Field(default=None, description="Optional comma-separated OpenRouter API keys")
    TOGETHER_API_KEY: Optional[str] = Field(default=None, description="Together AI API Key")
    NVIDIA_API_KEY: Optional[str] = Field(default=None, description="NVIDIA API Key (integrate.api.nvidia.com)")
    NVIDIA_API_KEY2: Optional[str] = Field(default=None, description="Additional NVIDIA API Key(s), comma-separated allowed")
    NVIDIA_API_KEY3: Optional[str] = Field(default=None, description="Additional NVIDIA API Key(s), comma-separated allowed")
    NVIDIA_API_KEYS: Optional[str] = Field(default=None, description="Optional comma-separated NVIDIA API keys")
    BRAIN_ROUND_ROBIN: bool = Field(default=False, description="Round-robin brain LLM calls across OpenRouter and NVIDIA key slots with no external backup")
    OPENAI_API_KEY: Optional[str] = Field(default=None, description="OpenAI API Key")
    DEEPSEEK_API_KEY: Optional[str] = Field(default=None, description="DeepSeek API Key")
    PERPLEXITY_API_KEY: Optional[str] = Field(default=None, description="Perplexity API Key")
    XAI_API_KEY: Optional[str] = Field(default=None, description="xAI Grok API Key")
    MOONSHOT_API_KEY: Optional[str] = Field(default=None, description="Moonshot Kimi API Key")
    BRIGHT_DATA_KEY: Optional[str] = Field(default=None, description="Opt-in Bright Data API Key for consumer AI surface & country-scoped tracking")
    BRIGHT_DATA_DATASET_CHATGPT: Optional[str] = None
    BRIGHT_DATA_DATASET_PERPLEXITY: Optional[str] = None
    BRIGHT_DATA_DATASET_GEMINI: Optional[str] = None
    BRIGHT_DATA_DATASET_GOOGLE_AI: Optional[str] = None
    ENABLE_AGENT_DISCOVERY: bool = Field(default=False, description="Opt-in /llms.txt, /llms-full.txt, and Accept: text/markdown discovery routes")
    
    # Generic Overrides (Optional)
    LLM_API_KEY: Optional[str] = Field(default=None, description="Generic LLM API Key override")
    LLM_BASE_URL: Optional[str] = Field(default=None, description="Generic LLM Base URL override")
    
    # Model Configuration (Set LLM_MODEL to apply one model to all tasks, or set FAST/REASONING individually)
    LLM_MODEL: Optional[str] = Field(default=None, description="Global model override for all tasks (e.g. llama-3.1-8b-instant, gemini-2.0-flash)")
    LLM_MODEL_FAST: Optional[str] = None
    LLM_MODEL_REASONING: Optional[str] = None
    LLM_MODEL_CRITIC: Optional[str] = None
    LLM_MODEL_SYNTHESIS: Optional[str] = None

    # Provider specific model overrides
    ANTHROPIC_MODEL: Optional[str] = None
    ANTHROPIC_MODEL_FAST: Optional[str] = None
    ANTHROPIC_MODEL_REASONING: Optional[str] = None
    GROQ_MODEL: Optional[str] = None
    GROQ_MODEL_FAST: Optional[str] = None
    GROQ_MODEL_REASONING: Optional[str] = None
    GEMINI_MODEL: Optional[str] = None
    GEMINI_MODEL_FAST: Optional[str] = None
    GEMINI_MODEL_REASONING: Optional[str] = None
    OPENAI_MODEL: Optional[str] = None
    OPENAI_MODEL_FAST: Optional[str] = None
    OPENAI_MODEL_REASONING: Optional[str] = None
    OPENROUTER_MODEL: Optional[str] = None
    OPENROUTER_MODEL_FAST: Optional[str] = None
    OPENROUTER_MODEL_REASONING: Optional[str] = None
    OPENROUTER_PROVIDER_ONLY: Optional[str] = Field(default=None, description="Comma-separated OpenRouter provider.only routing list (e.g. google-vertex/global)")
    OPENROUTER_ALLOW_FALLBACKS: bool = Field(default=True, description="OpenRouter provider.allow_fallbacks flag when OPENROUTER_PROVIDER_ONLY is set")
    OPENROUTER_REASONING_EFFORT: Optional[str] = Field(default=None, description="Default OpenRouter reasoning.effort (low | medium | high)")
    OPENROUTER_SITE_URL: Optional[str] = Field(default="https://dristik.ai", description="HTTP-Referer header for OpenRouter rankings")
    OPENROUTER_SITE_NAME: Optional[str] = Field(default="Dristik AI", description="X-Title header for OpenRouter rankings")
    TOGETHER_MODEL: Optional[str] = None
    NVIDIA_BASE_URL: str = Field(default="https://integrate.api.nvidia.com/v1", description="NVIDIA NIM Base URL")
    NVIDIA_MODEL: Optional[str] = None
    NVIDIA_MODEL_FAST: Optional[str] = None
    NVIDIA_MODEL_REASONING: Optional[str] = None
    NVIDIA_MODEL_FALLBACK: Optional[str] = Field(default=None, description="Fallback model on NVIDIA NIM before failing over to another slot")
    NVIDIA_ENABLE_THINKING: bool = Field(default=False, description="Opt-in thinking mode for NVIDIA Nemotron analytical/deep tiers")
    NVIDIA_STREAMING: bool = Field(default=False, description="Opt-in SSE streaming for NVIDIA NIM analytical/deep calls")
    NVIDIA_RPM: int = Field(default=30, description="Client-side request ceiling per minute for NVIDIA NIM; the limiter lowers it on 429s and earns it back on successes")
    OPENROUTER_RPM: int = Field(default=300, description="Client-side request ceiling per minute for OpenRouter (paid keys have no low per-minute cap)")
    OPENROUTER_TPM: int = Field(default=1000000, description="Client-side token ceiling per minute for OpenRouter; the old fixed 60k throttled specialist agents into timeouts")
    NVIDIA_TPM: int = Field(default=250000, description="Client-side token budget per minute for NVIDIA NIM (estimate includes half of max_tokens)")
    NVIDIA_MIN_CALL_TIMEOUT_SECONDS: int = Field(default=60, description="Floor for a single NVIDIA call; large evidence prompts often take 20-40s")
    NVIDIA_AGENT_TIMEOUT_SECONDS: int = Field(default=240, description="Wall-clock budget per specialist agent on NVIDIA, including queueing for a call slot")
    NVIDIA_DEEP_ANALYSIS_MAX_TOKENS: int = Field(default=16384, description="Total generation token budget for NVIDIA deep analysis calls")

    # AI Citation Tracker Engine Configuration
    AI_CITATION_PROVIDER: Optional[str] = Field(default=None, description="Default provider for AI citation engines (e.g. openrouter)")
    AI_CITATION_CROSS_PROVIDER: bool = Field(default=False, description="Enable multi-engine citation tracker fan-out across providers")
    AI_CITATION_CLAUDE_ACTIVE: Optional[bool] = None
    AI_CITATION_CLAUDE_PROVIDER: Optional[str] = None
    AI_CITATION_CLAUDE_API_KEY: Optional[str] = None
    AI_CITATION_CLAUDE_MODEL: Optional[str] = None

    AI_CITATION_LLAMA_ACTIVE: Optional[bool] = None
    AI_CITATION_LLAMA_PROVIDER: Optional[str] = None
    AI_CITATION_LLAMA_API_KEY: Optional[str] = None
    AI_CITATION_LLAMA_MODEL: Optional[str] = None

    AI_CITATION_GEMINI_ACTIVE: Optional[bool] = None
    AI_CITATION_GEMINI_PROVIDER: Optional[str] = None
    AI_CITATION_GEMINI_API_KEY: Optional[str] = None
    AI_CITATION_GEMINI_MODEL: Optional[str] = None

    AI_CITATION_CHATGPT_ACTIVE: Optional[bool] = None
    AI_CITATION_CHATGPT_PROVIDER: Optional[str] = None
    AI_CITATION_CHATGPT_API_KEY: Optional[str] = None
    AI_CITATION_CHATGPT_MODEL: Optional[str] = None

    AI_CITATION_PERPLEXITY_ACTIVE: Optional[bool] = None
    AI_CITATION_PERPLEXITY_PROVIDER: Optional[str] = None
    AI_CITATION_PERPLEXITY_API_KEY: Optional[str] = None
    AI_CITATION_PERPLEXITY_MODEL: Optional[str] = None

    AI_CITATION_DEEPSEEK_ACTIVE: Optional[bool] = None
    AI_CITATION_DEEPSEEK_PROVIDER: Optional[str] = None
    AI_CITATION_DEEPSEEK_API_KEY: Optional[str] = None
    AI_CITATION_DEEPSEEK_MODEL: Optional[str] = None

    AI_CITATION_QWEN_ACTIVE: Optional[bool] = None
    AI_CITATION_QWEN_PROVIDER: Optional[str] = None
    AI_CITATION_QWEN_API_KEY: Optional[str] = None
    AI_CITATION_QWEN_MODEL: Optional[str] = None

    AI_CITATION_GROK_ACTIVE: Optional[bool] = None
    AI_CITATION_GROK_PROVIDER: Optional[str] = None
    AI_CITATION_GROK_API_KEY: Optional[str] = None
    AI_CITATION_GROK_MODEL: Optional[str] = None

    AI_CITATION_KIMI_ACTIVE: Optional[bool] = None
    AI_CITATION_KIMI_PROVIDER: Optional[str] = None
    AI_CITATION_KIMI_API_KEY: Optional[str] = None
    AI_CITATION_KIMI_MODEL: Optional[str] = None

    AI_CITATION_NVIDIA_ACTIVE: Optional[bool] = None
    AI_CITATION_NVIDIA_PROVIDER: Optional[str] = None
    AI_CITATION_NVIDIA_API_KEY: Optional[str] = None
    AI_CITATION_NVIDIA_MODEL: Optional[str] = None

    # Legacy Together AI fields for backwards compatibility
    TOGETHER_BASE_URL: str = "https://api.together.xyz/v1"
    TOGETHER_MODEL_FAST: str = "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo"
    TOGETHER_MODEL_REASONING: str = "meta-llama/Llama-3.3-70B-Instruct-Turbo"
    TOGETHER_MODEL_CRITIC: str = "meta-llama/Llama-3.3-70B-Instruct-Turbo"
    TOGETHER_MODEL_SYNTHESIS: str = "meta-llama/Llama-3.3-70B-Instruct-Turbo"

    # Local Self-Hosted LLM (Ollama / LM Studio / llama.cpp OpenAI-compatible endpoint)
    LOCAL_LLM_BASE_URL: str = Field(default="http://127.0.0.1:11434/v1", description="OpenAI-compatible base URL for local Ollama / LM Studio / llama.cpp server")
    LOCAL_LLM_MODEL: Optional[str] = Field(default=None, description="Local model name when LLM_PROVIDER=local (e.g. qwen2.5:1.5b-instruct, qwen2.5:3b-instruct)")
    LOCAL_LLM_MODEL_FAST: Optional[str] = Field(default=None, description="Optional fast local model override")
    LOCAL_LLM_MODEL_REASONING: Optional[str] = Field(default=None, description="Optional reasoning local model override")
    LOCAL_LLM_API_KEY: str = Field(default="local", description="Local bearer token (Ollama accepts any non-empty string)")
    
    # Inference Parameters
    LLM_TEMPERATURE: float = 0.2
    LLM_MAX_TOKENS: int = 3000
    LLM_TIMEOUT_SECONDS: int = 60
    LLM_MAX_RETRIES: int = 3
    LLM_RATE_LIMIT_RETRIES: int = Field(default=6, description="Attempts per provider when the only failure is a rate limit (429/503/529)")
    LLM_MAX_CONCURRENCY: int = Field(default=2, description="Max concurrent in-flight requests per LLM provider to eliminate 429 thundering herd")
    ANTHROPIC_RPM: int = Field(default=15, description="Requests per minute limit for Anthropic Messages API")
    ANTHROPIC_TPM: int = Field(default=40000, description="Tokens per minute limit for Anthropic Messages API")
    ENABLE_CROSS_PROVIDER_CASCADE: bool = Field(default=True, description="Cascade to secondary provider if primary provider is exhausted")
    ENABLE_LLM_RESPONSE_CACHE: bool = Field(default=True, description="Enable exact-match in-memory response cache for idempotent queries")
    LLM_CACHE_TTL_SECONDS: int = Field(default=3600, description="TTL in seconds for cached LLM responses")
    MAX_LLM_COPY_PAGES: int = Field(default=4, description="Max strategic high-priority pages to run deep LLM copywriting rewrites on")
    # Actual USD per 1M tokens you pay. Both must be set. They override the
    # published list price for every call the provider did not bill in-band.
    LLM_COST_INPUT_PER_MILLION: Optional[float] = None
    LLM_COST_OUTPUT_PER_MILLION: Optional[float] = None
    # JSON rates for specific models. A provider bill still wins.
    # {"groq/openai/gpt-oss-20b": {"input": 0.075, "output": 0.30}}
    LLM_MODEL_PRICES: Optional[str] = None
    
    # Legacy aliases
    TOGETHER_TEMPERATURE: float = 0.2
    TOGETHER_MAX_TOKENS: int = 3000
    TOGETHER_TIMEOUT_SECONDS: int = 60
    TOGETHER_MAX_RETRIES: int = 3
    
    # Embedding Configuration (HuggingFace local E5-Small & OpenRouter remote)
    EMBEDDING_PROVIDER: str = Field(default="huggingface", description="Embedding provider: huggingface (local) | openrouter")
    EMBEDDING_MODEL: str = Field(default="intfloat/e5-small-v2", description="Embedding model identifier (~130MB, 384-dim)")
    EMBEDDING_API_KEY: Optional[str] = Field(default=None, description="API key if using openrouter embedding provider")
    EMBEDDING_BASE_URL: str = Field(default="https://openrouter.ai/api/v1", description="API base URL for remote embeddings")
    EMBEDDING_DEVICE: str = Field(default="cpu", description="Embedding device for local huggingface: cpu | mps | cuda | auto")
    EMBEDDING_BATCH_SIZE: int = Field(default=32, description="Batch size for generating embeddings")
    HF_TOKEN: Optional[str] = Field(default=None, description="Hugging Face API token for authenticated Hub access and higher rate limits")
    HUGGINGFACE_TOKEN: Optional[str] = Field(default=None, description="Hugging Face API token alias")

    # Crawling & Ingestion
    FIRECRAWL_API_KEY: Optional[str] = None
    MAX_CRAWL_PAGES: Any = Field(default=5, description="Page limit or tier: quick (5) | standard (20) | expanded (50) | deep (500) | full_site (10000)")
    # Analyzed-URL budgets. These are plan caps, not a promise of an unlimited crawl.
    CRAWL_PAGE_CAP: int = 500
    FULL_SITE_MAX_PAGES: int = Field(default=10000, ge=100, le=50000)
    FULL_SITE_CONCURRENCY: int = Field(default=8, ge=1, le=20)
    CRAWL_CHECKPOINT_INTERVAL: int = Field(default=50, ge=5, le=500)
    DEFAULT_JS_RENDER_MODE: str = Field(default="auto", description="auto | always | off")
    CRAWL_TIERS: Dict[str, int] = Field(
        default_factory=lambda: {
            "quick": 5,
            "starter": 5,
            "standard": 20,
            "growth": 20,
            "expanded": 50,
            "professional": 50,
            "deep": 500,
            "enterprise": 2500,
            "full": 10000,
            "full_site": 10000,
            "max": 10000,
        }
    )
    CRAWL_TIMEOUT_SECONDS: int = Field(default=15, ge=1, le=120)
    CRAWL_CONCURRENCY: int = Field(default=3, ge=1, le=20)
    JS_RENDER_THIN_PAGES: bool = True
    FIRECRAWL_WAIT_MS: int = 3000
    PLAYWRIGHT_ENABLED: bool = True
    PLAYWRIGHT_TIMEOUT_MS: int = 15000
    RENDER_MAX_SCROLLS: int = Field(default=3, ge=0, le=10, description="Scrolls per JS render to load lazy content (infinite scroll stops here)")
    RENDER_MAX_SCROLL_PX: int = Field(default=15000, ge=1000, le=100000, description="Stop scrolling once the page is this tall")
    PLAYWRIGHT_HEADLESS: bool = True
    # Visual Website Intelligence & Capture Budgets
    VISUAL_CAPTURE_ENABLED: bool = True
    VISUAL_CAPTURE_MAX_PAGES: int = Field(default=10, ge=0, le=100)
    VISUAL_CAPTURE_MAX_HEIGHT: int = Field(default=10000, ge=900, le=30000)
    VISUAL_CAPTURE_VIEWPORT_WIDTH: int = Field(default=1440, ge=320, le=2560)
    VISUAL_CAPTURE_VIEWPORT_HEIGHT: int = Field(default=900, ge=480, le=1600)
    VISUAL_CAPTURE_SECTION_PREVIEWS: bool = True
    VISUAL_CAPTURE_SECTION_MAX_WIDTH: int = Field(default=960, ge=320, le=1920)
    VISUAL_CAPTURE_SECTION_PADDING_PX: int = Field(default=16, ge=0, le=64)
    VISUAL_CAPTURE_IMAGE_QUALITY: int = Field(default=80, ge=40, le=95)
    VISUAL_MAX_IMAGE_BYTES: int = Field(default=8 * 1024 * 1024, ge=65536, le=32 * 1024 * 1024)
    # Durable Execution Event History & Live Stream
    EXECUTION_EVENT_PERSISTENCE: bool = True
    EXECUTION_EVENT_REPLAY_LIMIT: int = Field(default=1000, ge=50, le=10000)
    LIVE_STREAM_HEARTBEAT_SECONDS: int = Field(default=12, ge=5, le=60)
    # HTML / PDF Report Visual Embedding
    REPORT_VISUALS_ENABLED: bool = True
    REPORT_MAX_VISUALS: int = Field(default=30, ge=0, le=150)
    REPORT_VISUAL_MAX_HEIGHT: int = Field(default=155, ge=80, le=400)
    USER_AGENT: str = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"

    def get_max_crawl_pages(self, override: Optional[Any] = None) -> int:
        """
        Resolves the analyzed-URL budget.
        quick=5, standard=20, expanded=50, deep=500, full_site=10000.
        'all', 'full', 'full_site', and '-1' use FULL_SITE_MAX_PAGES.
        """
        raw = override if override is not None else self.MAX_CRAWL_PAGES
        full_cap = int(getattr(self, "FULL_SITE_MAX_PAGES", 10000) or 10000)
        cap = max(int(self.CRAWL_PAGE_CAP or 500), full_cap)
        if isinstance(raw, str):
            s = raw.strip().lower()
            if s in ("all", "-1", "full", "full_site", "max"):
                return full_cap
            if s in self.CRAWL_TIERS:
                return min(self.CRAWL_TIERS[s], cap)
            try:
                requested = int(s)
            except ValueError:
                return self.CRAWL_TIERS.get("quick", 5)
            if requested <= 0:
                return full_cap
            return min(requested, cap)
        try:
            val = int(raw)
        except (ValueError, TypeError):
            return self.CRAWL_TIERS.get("quick", 5)
        if val <= 0:
            return full_cap
        return min(val, cap)
    
    # Timezone used for every timestamp printed in reports (IANA name, e.g. "Asia/Kolkata").
    REPORT_TIMEZONE: str = Field(default="UTC", description="Report display timezone; never the host's local zone")

    # Security
    SSRF_PROTECTION_ENABLED: bool = True
    ALLOWED_SCHEMES: List[str] = ["http", "https"]
    AUTH_SECRET: str = Field(default="dristik-dev-secret-change-me", description="Secret used to bind session tokens")
    AUTH_DATABASE_PATH: str = Field(default=data_path("dristik.db"))
    AUDIT_DATABASE_PATH: str = Field(default=data_path("dristik_audits.db"))
    # Database & Persistence Configuration
    DATABASE_URL: str = Field(
        default=f"sqlite:///{data_path('dristik.db')}",
        description="Unified PostgreSQL or SQLite connection string"
    )
    DB_POOL_SIZE: int = Field(
        default=10,
        ge=1,
        le=100,
        description="SQLAlchemy connection pool size for PostgreSQL"
    )
    DB_MAX_OVERFLOW: int = Field(
        default=20,
        ge=0,
        le=100,
        description="SQLAlchemy connection max overflow for PostgreSQL"
    )
    DB_POOL_TIMEOUT: int = Field(
        default=30,
        ge=1,
        le=300,
        description="SQLAlchemy connection checkout timeout in seconds"
    )
    DB_POOL_RECYCLE: int = Field(
        default=1800,
        ge=60,
        le=86400,
        description="SQLAlchemy connection recycle time in seconds"
    )
    DB_POOL_PRE_PING: bool = Field(
        default=True,
        description="SQLAlchemy pool pre-ping connection liveness verification"
    )
    DB_CONNECT_TIMEOUT: int = Field(
        default=5,
        ge=1,
        le=300,
        description=(
            "Database connection handshake timeout in seconds for PostgreSQL"
        ),
    )
    SESSION_DAYS: int = 14
    FRONTEND_URL: str = "http://localhost:5173"
    # Public base of this API as browsers reach it (e.g. https://api.dristik.ai/api/v1). Used in the
    # site tracking snippet; when unset the snippet uses the URL the request arrived on.
    PUBLIC_API_URL: Optional[str] = None
    SYSTEM_ADMIN_EMAIL: str = "admin@dristik.ai"
    SYSTEM_ADMIN_PASSWORD: str = "DristikAdmin1!"
    SYSTEM_ADMIN_NAME: str = "Dristik Admin"
    
    # Budget & Cost Limits (Phase 2 dynamic ₹20–₹30/page Frontier AI budget scaling)
    ENFORCE_HARD_BUDGET_CAP: bool = Field(default=False, description="Toggle hard USD enforcement in ModelRouter (disabled in favor of unit-based limits)")
    ENFORCE_CREDITS: bool = Field(default=True, description="Require sufficient org credit balance before launching audits")
    DEFAULT_NEW_ORG_CREDITS: int = Field(default=20, ge=0, description="Starter credits granted to newly created organizations")
    AI_DEPTH_MODE: str = Field(default="tiered_frontier", description="tiered_frontier (default) | frontier_all")
    AI_SLICE_MAX_CHARS: int = Field(default=1200, ge=200, le=8000, description="Max chars per evidence slice sent to LLM")
    AI_EVIDENCE_MAX_TOKENS: int = Field(default=12000, ge=1600, le=64000, description="Evidence token budget for non-Groq frontier providers")
    LLM_PROMPT_CACHING: bool = Field(default=False, description="Enable shared-prefix prompt ordering and provider cache_control breakpoints")
    LLM_STRICT_SCHEMA: bool = Field(default=False, description="Enable strict JSON Schema output enforcement on supported models")
    SPECIALIST_PRECONDITIONS: bool = Field(default=True, description="Skip specialists whose subject is absent on every crawled page (no forms, no video, single-language without hreflang, no drift baseline)")
    CRITIC_DEDUPE_CLAIMS: bool = Field(default=True, description="Review near-exact duplicate claims (same evidence, same severity, >=85% word overlap) once and share the verdict")
    CRITIC_SKIP_MEASURED: bool = Field(default=False, description="Verify code-measured claims deterministically instead of sending them to the AI critic")
    LLM_EFFORT_OVERRIDES: str = Field(default="{}", description="JSON map of capability -> low|medium|high thinking effort override")
    EVIDENCE_RANKING: bool = Field(default=False, description="Enable boilerplate stripping, deduplication, and relevance pruning in evidence packing")
    COPY_TEMPLATE_ADAPT: bool = Field(default=False, description="Enable template-based copywriting adaptation for large page groups")
    REPORTS_VIA_BATCH: bool = Field(default=False, description="Submit report narratives and chapters through Anthropic Message Batches API")
    REPORTS_BATCH_TIMEOUT_SECONDS: int = Field(default=1800, ge=60, description="Max wait for a report batch before falling back to a live call")
    OPENROUTER_CLAUDE_PROVIDER_ORDER: str = Field(default="Anthropic", description="Preferred OpenRouter provider(s) for Claude when prompt caching is on, so follow-up turns hit the same cache")
    REPORTS_BATCH_POLL_SECONDS: int = Field(default=20, ge=1, description="Batch status poll interval")
    AI_CITATION_REASONING_CAPS: str = Field(default="", description="Per-model reasoning token caps for citation calls, e.g. 'qwen/qwen3.8-flash=400'")
    GEO_DISCOVERY_CACHE_DB: Optional[str] = Field(default=None, description="SQLite path for the shared discovery-answer cache when REDIS_URL is unset")
    AI_DEDUPLICATE_TEMPLATES: bool = Field(default=True, description="Cluster repetitive templates on large sites while keeping 100% deterministic coverage")
    CRITIC_PROVIDER_OVERRIDE: Optional[str] = Field(default=None, description="Optional independent LLM provider for adversarial critic")
    # Stage 7b: AI Report & Deck Narrative Synthesis (5 PDFs + 5 PPTXs)
    ENABLE_AI_REPORT_NARRATIVES: bool = Field(default=True, description="Enable Stage 7b AI narrative synthesis for 5 PDFs + 5 PPTXs")
    REPORT_SIZING_MODE: str = Field(default="auto", description="Report depth sizing: 'auto', 'standard', or 'deep'")
    REPORT_BUDGET_SHARE_PCT: float = Field(default=0.15, ge=0.0, le=1.0, description="Max share of total audit budget allocated to Stage 7b reporting")
    REPORT_MIN_BUDGET_USD: float = Field(default=0.35, ge=0.0, description="Minimum USD reporting budget floor so small-site Executive PDF/PPT are never squeezed")
    REPORT_DEEP_MIN_PAGES: int = Field(default=50, ge=1, description="Auto-promote reporting tier to 'deep' when crawled pages exceed this threshold")
    REPORT_DEEP_MIN_FINDINGS: int = Field(default=60, ge=1, description="Auto-promote reporting tier to 'deep' when verified findings exceed this threshold")
    REPORT_CRITIC_SAMPLE_LOW_RISK: bool = Field(default=True, description="Always critic 100% of Executive/GEO/CRO; prioritize high-risk chapters on SEO/AEO")
    AUDIT_BASE_BUDGET_USD: float = Field(default=0.45, ge=0.0, description="Fixed site-level AI budget for Business Understanding, AEO 100-Q, Critic, Remediation")
    AUDIT_PER_PAGE_USD_TIER1: float = Field(default=0.30, ge=0.0, description="Per-page AI budget for pages 1-20 (~₹25.5/page)")
    AUDIT_PER_PAGE_USD_TIER2: float = Field(default=0.24, ge=0.0, description="Per-page AI budget for pages 21-50 (~₹20.4/page)")
    AUDIT_PER_PAGE_USD_TIER3: float = Field(default=0.18, ge=0.0, description="Per-page AI budget for pages 51+ (~₹15.3/page volume taper)")
    USD_TO_INR_RATE: float = Field(default=85.0, gt=0.0, description="USD to INR display conversion rate")
    AUDIT_ENTERPRISE_MIN_BUDGET_USD: float = Field(default=12.0, ge=0.0, description="Enterprise AI budget floor (fixed part) so small full-depth audits are not cut off")
    AUDIT_ENTERPRISE_MIN_PER_PAGE_USD: float = Field(default=0.20, ge=0.0, description="Enterprise AI budget floor (per-page part)")
    ENTERPRISE_AI_DEPTH_MODE: str = Field(default="tiered_frontier", description="Routing for Enterprise page packs: tiered_frontier (Sonnet strategy + copy quota, Luna page fan-out) or frontier_all (Sonnet everywhere, much higher cost)")
    CRAWL_SCALE_RULES_ENABLED: bool = Field(default=True, description="All tiers: per-page caps and e-commerce deep/light routing (pagination 2+, variants, search, account pages never use a deep page)")
    PAGE_CREDIT_WEIGHTING: bool = Field(default=True, description="All tiers: pages longer than 8,000 words use extra page credits (max 3 per URL)")
    ECOMMERCE_LIGHT_CHECKS_ENABLED: bool = Field(default=True, description="Run HTTP-only light checks (Enterprise pack allowance + paid add-on) on URLs that were not deep-analysed")
    LIGHT_CHECK_REQUESTS_PER_SECOND: float = Field(default=6.0, ge=0.5, le=20.0, description="Starting request rate for light checks and link checks")
    LIGHT_CHECK_MAX_REQUESTS_PER_SECOND: float = Field(default=15.0, ge=0.5, le=40.0, description="Adaptive ceiling: the rate rises toward this while the site answers fast, halves on 429/503/timeouts (30,000 checks: ~35 min at 15 rps, ~85 min at 6 rps)")
    LINK_STATUS_CHECKS_ENABLED: bool = Field(default=True, description="Check the HTTP status of up to 200 links per page (deduplicated site-wide, capped per audit)")
    PDF_OCR_ENABLED: bool = Field(default=True, description="OCR scanned PDFs (no text layer) with Tesseract during the Deep PDF audit")
    PDF_OCR_MAX_PAGES: int = Field(default=20, ge=1, le=200, description="Max pages OCR'd per scanned PDF")
    PDF_OCR_LANGUAGES: str = Field(default="eng+hin", description="Tesseract language packs (installed in the Docker image)")
    PDF_AUDIT_ENABLED: bool = Field(default=True, description="Inventory linked PDFs and deep-audit the top ones within the pack allowance")
    ANALYSIS_MAX_COST_USD: float = 5
    ANALYSIS_MAX_MODEL_CALLS: int = 300
    ANALYSIS_MAX_REASONING_CALLS: int = 40
    ANALYSIS_TIMEOUT_SECONDS: int = 300

    # GEO Live AI Citation Controls (100% env-controlled; absent keys stay NOT_CONFIGURED)
    ANTHROPIC_SEARCH_MODEL: Optional[str] = None
    ANTHROPIC_WEB_SEARCH_ENABLED: bool = True
    ANTHROPIC_WEB_SEARCH_MAX_USES: int = Field(default=1, ge=1, le=5)
    OPENAI_SEARCH_MODEL: Optional[str] = None
    # Public grader (unauthenticated). The live AI check spends platform money, so it has a
    # global daily budget and per-visitor limits; the visitor key is an HMAC of the address.
    PUBLIC_GRADER_DB_PATH: Optional[str] = None
    PUBLIC_GRADER_AI_ENABLED: bool = True
    PUBLIC_GRADER_AI_DAILY_BUDGET_USD: float = Field(default=2.00, ge=0.0)
    PUBLIC_GRADER_AI_DAILY_PROBES: int = Field(default=120, ge=0, le=10000)
    PUBLIC_GRADER_AI_PROMPTS: int = Field(default=3, ge=1, le=5)
    PUBLIC_GRADER_AI_MAX_ENGINES: int = Field(default=2, ge=1, le=4)
    PUBLIC_GRADER_AI_PER_GRADE_BUDGET_USD: float = Field(default=0.25, ge=0.0)
    PUBLIC_GRADER_AI_PER_CLIENT_DAILY: int = Field(default=3, ge=0, le=100)
    PUBLIC_GRADER_PER_CLIENT_DAILY: int = Field(default=30, ge=1, le=1000)
    PUBLIC_GRADER_RESULT_TTL_DAYS: int = Field(default=30, ge=1, le=365)
    GEO_AUDIT_DEFAULT_BUDGET_USD: float = Field(default=1.00, ge=0.0)
    GEO_AUDIT_MAX_LIVE_CALLS: int = Field(default=40, ge=1, le=1000)
    GEO_MAX_PROMPTS_QUICK: int = Field(default=5, ge=1, le=100)
    GEO_MAX_PROMPTS_STANDARD: int = Field(default=10, ge=1, le=200)
    GEO_MAX_PROMPTS_DEEP: int = Field(default=18, ge=1, le=200)
    GEO_CITATION_CACHE_TTL_HOURS: int = Field(default=24, ge=0, le=720)

    # Unified Persistence & Optional Distributed Queue
    UNIFIED_DATABASE_ENABLED: bool = True
    REDIS_URL: Optional[str] = None
    # Declared so the sandbox flag is configurable. Default keeps current behaviour (off).
    USE_LLM_SANDBOX_SYNTHESIS: bool = True
    
    # Razorpay Payment Gateway Configuration
    RAZORPAY_KEY_ID: Optional[str] = Field(default=None, description="Razorpay Key ID (e.g. rzp_test_xxx or rzp_live_xxx)")
    RAZORPAY_KEY_SECRET: Optional[str] = Field(default=None, description="Razorpay Key Secret")
    RAZORPAY_WEBHOOK_SECRET: Optional[str] = Field(default=None, description="Razorpay Webhook Secret")
    # GitHub App (repository remediation with narrowly scoped installation permissions)
    GITHUB_APP_ID: Optional[str] = None
    GITHUB_APP_SLUG: Optional[str] = None
    GITHUB_PRIVATE_KEY: Optional[str] = None  # PEM; literal "\\n" sequences are accepted
    GITHUB_WEBHOOK_SECRET: Optional[str] = None
    RAZORPAY_CURRENCY: str = "INR"
    # Shopify Admin API version used for reads (update as Shopify retires versions).
    SHOPIFY_API_VERSION: str = "2025-01"
    # Optional UPI payee address for UPI intent links. No intent link is offered when unset.
    SELLER_GSTIN: str = Field(default="", description="Your GSTIN. When set, 18% GST is added at checkout and shown on invoices (CGST+SGST or IGST)")
    SELLER_STATE_CODE: str = Field(default="", description="Seller's GST state code (defaults to the first 2 digits of SELLER_GSTIN)")
    SELLER_LEGAL_NAME: str = Field(default="Dristik AI", description="Legal name printed on tax invoices")
    SELLER_ADDRESS: str = Field(default="Bangalore, Karnataka, India", description="Registered address printed on tax invoices")
    GST_SAC_CODE: str = Field(default="", description="SAC code for the service on invoices (confirm with your CA)")
    RAZORPAY_UPI_VPA: Optional[str] = None

    # Crawl resource safety. Enforced against decoded response bytes per URL.
    CRAWL_MAX_RESPONSE_BYTES: int = Field(default=5 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    CRAWL_COMPACT_OVERSIZE_HTML: bool = Field(default=True, description="Pages over CRAWL_MAX_RESPONSE_BYTES: strip bloat (scripts, CSS, inline SVG, base64 images) and keep all content, instead of failing")
    CRAWL_HARD_MAX_RESPONSE_BYTES: int = Field(default=25 * 1024 * 1024, ge=1024, le=200 * 1024 * 1024, description="Largest HTML download for compaction; only beyond this is the end of a page not received")
    CRAWL_MAX_SITEMAP_BYTES: int = Field(default=2 * 1024 * 1024, ge=1024, le=10 * 1024 * 1024)

    # External ground truth. Absent keys stay NOT_CONFIGURED. Never invent the metric.
    CRUX_API_KEY: Optional[str] = Field(default=None, description="Chrome UX Report API key. Not a substitute for lab TTFB.")
    GOOGLE_CRUX_API_KEY: Optional[str] = Field(default=None, description="Chrome UX Report API key alias.")
    PAGESPEED_API_KEY: Optional[str] = Field(default=None, description="Google PageSpeed Insights API key.")
    GOOGLE_PAGESPEED_API_KEY: Optional[str] = Field(default=None, description="Google PageSpeed Insights API key alias.")
    DATAFORSEO_LOGIN: Optional[str] = None
    DATAFORSEO_PASSWORD: Optional[str] = None
    CLEARBIT_API_KEY: Optional[str] = None
    BUILTWITH_API_KEY: Optional[str] = None
    CRUNCHBASE_API_KEY: Optional[str] = None
    G2_API_KEY: Optional[str] = None
    LINKEDIN_API_KEY: Optional[str] = None
    GOOGLE_CLIENT_ID: Optional[str] = None
    GOOGLE_CLIENT_SECRET: Optional[str] = None
    GOOGLE_OAUTH_REDIRECT_URI: Optional[str] = None
    OAUTH_REDIRECT_URI: Optional[str] = None
    GITHUB_CLIENT_ID: Optional[str] = None
    GITHUB_CLIENT_SECRET: Optional[str] = None
    # Optional dedicated SSO client ID/secrets (falls back to GOOGLE_CLIENT_ID / GITHUB_CLIENT_ID if unset)
    GOOGLE_SSO_CLIENT_ID: Optional[str] = None
    GOOGLE_SSO_CLIENT_SECRET: Optional[str] = None
    GITHUB_SSO_CLIENT_ID: Optional[str] = None
    GITHUB_SSO_CLIENT_SECRET: Optional[str] = None
    SHOPIFY_CLIENT_ID: Optional[str] = None
    SHOPIFY_CLIENT_SECRET: Optional[str] = None
    WEBFLOW_CLIENT_ID: Optional[str] = None
    WEBFLOW_CLIENT_SECRET: Optional[str] = None
    HUBSPOT_CLIENT_ID: Optional[str] = None
    HUBSPOT_CLIENT_SECRET: Optional[str] = None
    SALESFORCE_CLIENT_ID: Optional[str] = None
    SALESFORCE_CLIENT_SECRET: Optional[str] = None
    STRIPE_CLIENT_ID: Optional[str] = None
    STRIPE_CLIENT_SECRET: Optional[str] = None
    LINKEDIN_CLIENT_ID: Optional[str] = None
    LINKEDIN_CLIENT_SECRET: Optional[str] = None
    SLACK_CLIENT_ID: Optional[str] = None
    SLACK_CLIENT_SECRET: Optional[str] = None
    INSTAGRAM_CLIENT_ID: Optional[str] = None
    INSTAGRAM_CLIENT_SECRET: Optional[str] = None
    WHATSAPP_BUSINESS_CLIENT_ID: Optional[str] = None
    WHATSAPP_BUSINESS_CLIENT_SECRET: Optional[str] = None
    SLACK_SIGNING_SECRET: Optional[str] = None
    META_APP_SECRET: Optional[str] = None
    META_WEBHOOK_VERIFY_TOKEN: Optional[str] = None
    WORDPRESS_CLIENT_ID: Optional[str] = None
    WORDPRESS_CLIENT_SECRET: Optional[str] = None
    GOOGLE_APPLICATION_CREDENTIALS: Optional[str] = None
    GA4_PROPERTY_ID: Optional[str] = None
    GA4_BIGQUERY_PROJECT_ID: Optional[str] = None
    GA4_BIGQUERY_DATASET: Optional[str] = None
    GSC_SITE_URL: Optional[str] = None

    # Session Replay & Behavioral Heatmaps (Zero-Fake Policy: unset => NOT_CONNECTED)
    POSTHOG_API_KEY: Optional[str] = None
    POSTHOG_PROJECT_ID: Optional[str] = None
    POSTHOG_HOST: str = "https://us.posthog.com"  # EU projects: https://eu.posthog.com
    CLARITY_API_TOKEN: Optional[str] = None
    CLARITY_PROJECT_ID: Optional[str] = None

    # Experimentation Platforms (GrowthBook / PostHog Experiments)
    GROWTHBOOK_API_KEY: Optional[str] = None
    GROWTHBOOK_API_HOST: str = "https://api.growthbook.io"
    GROWTHBOOK_CLIENT_KEY: Optional[str] = None

    # Ecommerce & CRM Reconciliation Credentials
    SHOPIFY_STORE_DOMAIN: Optional[str] = None
    SHOPIFY_ACCESS_TOKEN: Optional[str] = None
    SHOPIFY_WEBHOOK_SECRET: Optional[str] = None
    WOOCOMMERCE_URL: Optional[str] = None
    WOOCOMMERCE_CONSUMER_KEY: Optional[str] = None
    WOOCOMMERCE_CONSUMER_SECRET: Optional[str] = None
    WOOCOMMERCE_WEBHOOK_SECRET: Optional[str] = None
    HUBSPOT_API_KEY: Optional[str] = None
    STRIPE_API_KEY: Optional[str] = None
    STRIPE_WEBHOOK_SECRET: Optional[str] = None

    # Privacy, Retention, Security & Ingestion Governance
    # 32-byte key (base64/urlsafe-base64, a Fernet key, or 64 hex chars) for tenant credentials.
    CREDENTIAL_ENCRYPTION_KEY: Optional[str] = None
    # Comma-separated previous keys, still accepted for decryption during rotation.
    CREDENTIAL_ENCRYPTION_KEY_PREVIOUS: Optional[str] = None
    INGEST_RATE_LIMIT_PER_MIN: int = 600
    INGEST_MAX_PAYLOAD_BYTES: int = 262144
    BEHAVIORAL_RETENTION_DAYS: int = 90
    DATA_FRESHNESS_SLA_HOURS: int = 24
    DEFAULT_BASE_CURRENCY: str = "INR"

    # ------------------------------------------------------------------
    # External Authority & Entity Intelligence
    # Application credentials only. Customer OAuth tokens are encrypted
    # in the external-authority database and are never read from here.
    # ------------------------------------------------------------------
    GOOGLE_OAUTH_CLIENT_ID: Optional[str] = None
    GOOGLE_OAUTH_CLIENT_SECRET: Optional[str] = None
    GSC_ENABLED: bool = True
    GA4_ENABLED: bool = True
    GBP_ENABLED: bool = True
    GSC_URL_INSPECTION_ENABLED: bool = False
    EXTERNAL_GSC_ROW_LIMIT: int = 250

    BING_WEBMASTER_ENABLED: bool = True
    BING_OAUTH_CLIENT_ID: Optional[str] = None
    BING_OAUTH_CLIENT_SECRET: Optional[str] = None
    BING_OAUTH_REDIRECT_URI: Optional[str] = None
    # Bing Webmaster has its own OAuth service (not Microsoft Entra / Graph).
    # https://learn.microsoft.com/en-us/bingwebmaster/oauth2
    BING_OAUTH_AUTHORIZE_URL: str = "https://www.bing.com/webmasters/oauth/authorize"
    BING_OAUTH_TOKEN_URL: str = "https://www.bing.com/webmasters/oauth/token"
    BING_OAUTH_SCOPE: str = "webmaster.read"

    AHREFS_ENABLED: bool = True
    AHREFS_CLIENT_ID: Optional[str] = None
    AHREFS_CLIENT_SECRET: Optional[str] = None
    AHREFS_REDIRECT_URI: Optional[str] = None
    AHREFS_API_KEY: Optional[str] = None
    AHREFS_AUTHORIZE_URL: str = "https://app.ahrefs.com/web/oauth/authorize"
    AHREFS_TOKEN_URL: str = "https://api.ahrefs.com/v3/oauth/token"

    SEMRUSH_ENABLED: bool = True
    SEMRUSH_CLIENT_ID: Optional[str] = None
    SEMRUSH_CLIENT_SECRET: Optional[str] = None
    SEMRUSH_REDIRECT_URI: Optional[str] = None
    SEMRUSH_API_KEY: Optional[str] = None
    SEMRUSH_AUTHORIZE_URL: str = "https://oauth.semrush.com/oauth2/authorize"
    SEMRUSH_TOKEN_URL: str = "https://oauth.semrush.com/oauth2/token"

    MAJESTIC_ENABLED: bool = True
    MAJESTIC_API_KEY: Optional[str] = None

    # Disabled by default: the Moz v3 request shape has not been verified against current docs.
    MOZ_ENABLED: bool = False
    MOZ_API_KEY: Optional[str] = None

    COMMONCRAWL_GRAPH_ENABLED: bool = True

    INDEXNOW_ENABLED: bool = True
    INDEXNOW_KEY: Optional[str] = None
    INDEXNOW_KEY_LOCATION: Optional[str] = None

    SEO_DATA_PROVIDER: Optional[str] = None
    DATAFORSEO_ENABLED: bool = True
    DATAFORSEO_AI_ENABLED: bool = True
    GEO_AI_ROUTING_PROVIDER: str = "auto"  # "direct" | "dataforseo" | "auto"
    SERPAPI_ENABLED: bool = False
    SERPAPI_KEY: Optional[str] = None

    BRAND_MENTIONS_ENABLED: bool = False
    BRAND_MENTIONS_PROVIDER: Optional[str] = None
    BRAND_MENTIONS_API_KEY: Optional[str] = None
    BRAND_MENTIONS_BASE_URL: Optional[str] = None
    BRAND_MENTIONS_SENTIMENT_ENABLED: bool = False

    CITATIONS_ENABLED: bool = False
    CITATIONS_PROVIDER: Optional[str] = None
    CITATIONS_API_KEY: Optional[str] = None
    CITATIONS_BASE_URL: Optional[str] = None

    EXTERNAL_INTEGRATION_ENCRYPTION_KEY: Optional[str] = None
    OAUTH_STATE_TTL_SECONDS: int = 600
    OAUTH_TOKEN_REFRESH_ENABLED: bool = True
    # Hard-disabled in code. Tokens are never written to logs.
    OAUTH_DEBUG_LOG_TOKENS: bool = False

    EXTERNAL_AUTHORITY_DB_PATH: str = data_path("external_authority.db")
    EXTERNAL_COLLECTION_PLAN: str = "STANDARD"
    EXTERNAL_SYNC_ON_AUDIT: bool = False
    EXTERNAL_SYNC_REFRESH_HOURS_FREE: int = 24
    EXTERNAL_SYNC_REFRESH_HOURS_STANDARD: int = 12
    EXTERNAL_SYNC_REFRESH_HOURS_ADVANCED: int = 168
    EXTERNAL_PROVIDER_TIMEOUT_SECONDS: float = 20.0
    EXTERNAL_OAUTH_REDIRECT_URI: Optional[str] = None

    def get_google_sso_client(self) -> tuple[Optional[str], Optional[str]]:
        cid = self.GOOGLE_SSO_CLIENT_ID or self.GOOGLE_CLIENT_ID
        sec = self.GOOGLE_SSO_CLIENT_SECRET or self.GOOGLE_CLIENT_SECRET
        return cid, sec

    def get_external_google_oauth(self) -> tuple[Optional[str], Optional[str]]:
        """Application OAuth client for Search Console, GA4, and Business Profile."""
        cid = self.GOOGLE_OAUTH_CLIENT_ID or self.GOOGLE_CLIENT_ID
        sec = self.GOOGLE_OAUTH_CLIENT_SECRET or self.GOOGLE_CLIENT_SECRET
        return cid, sec

    def external_oauth_redirect_uri(self) -> str:
        explicit = (self.EXTERNAL_OAUTH_REDIRECT_URI or self.GOOGLE_OAUTH_REDIRECT_URI or "").strip()
        if explicit:
            return explicit
        return "http://localhost:8000/api/v1/external-authority/oauth/callback"

    def registered_google_redirect_uri(self) -> Optional[str]:
        """Callback registered on the Google OAuth client, when one is configured.

        When configured, Google sign-in and Google connectors send this URI.
        """
        explicit = (self.GOOGLE_OAUTH_REDIRECT_URI or self.EXTERNAL_OAUTH_REDIRECT_URI or "").strip()
        if explicit:
            return explicit
        return None

    def get_github_sso_client(self) -> tuple[Optional[str], Optional[str]]:
        cid = self.GITHUB_SSO_CLIENT_ID or self.GITHUB_CLIENT_ID
        sec = self.GITHUB_SSO_CLIENT_SECRET or self.GITHUB_CLIENT_SECRET
        return cid, sec

    # Notifications. Missing SMTP reports delivery_status=not_configured.
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_FROM: Optional[str] = None
    NOTIFY_EMAIL: Optional[str] = None

    # Data Integrity & Production Safety Guardrails
    PRODUCTION_DATA_INTEGRITY_MODE: bool = Field(
        default=True,
        description="Zero-Fake integrity mode: blocks mock payments, fake signatures, and ungrounded fallbacks"
    )
    ALLOW_PAYMENT_TEST_MOCKS: bool = Field(
        default=False,
        description="Strictly for isolated automated tests in non-production environments"
    )

    # Universal AI Connect & External AI Integration
    DRISTIK_CONNECT_FERNET_KEY: Optional[str] = Field(
        default=None,
        description="Fernet symmetric encryption key for secure tenant provider credential storage",
    )
    DRISTIK_MCP_PUBLIC_URL: Optional[str] = Field(
        default=None,
        description="Public internet-accessible HTTPS endpoint for external AI MCP connections",
    )
    DRISTIK_CONNECT_IDENTITY_DOMAIN: str = Field(
        default="connect.dristik.ai",
        description="Domain for issued AI connection identities",
    )

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def validate_and_normalize_database_url(cls, v: Any) -> str:
        if not v or not isinstance(v, str) or not v.strip():
            return f"sqlite:///{data_path('dristik.db')}"
        url_str = v.strip()
        if url_str.startswith("postgres://"):
            url_str = "postgresql://" + url_str[len("postgres://"):]
        supported_schemes = (
            "sqlite://",
            "sqlite+pysqlite://",
            "postgresql://",
            "postgresql+psycopg://",
            "postgresql+psycopg2://",
            "postgresql+asyncpg://",
            "postgresql+pg8000://",
        )
        if not any(url_str.startswith(scheme) for scheme in supported_schemes):
            raise ValueError(
                f"Unsupported database scheme in DATABASE_URL: '{url_str}'. "
                "Must be a valid SQLite or PostgreSQL URL."
            )
        return url_str

    @property
    def is_sqlite(self) -> bool:
        return self.DATABASE_URL.startswith("sqlite")

    @property
    def sqlite_db_path(self) -> Optional[str]:
        if (
            not self.is_sqlite
            or self.DATABASE_URL.startswith("sqlite:///:memory:")
        ):
            return None
        if "///" in self.DATABASE_URL:
            return self.DATABASE_URL.split("///", 1)[1]
        return None

    model_config = SettingsConfigDict(
        env_file=None if _UNDER_PYTEST else (".env", "backend/.env", "../backend/.env"),
        env_file_encoding="utf-8",
        extra="ignore"
    )

    @staticmethod
    def _coerce_groq_model(name: Optional[str], fallback: str) -> str:
        """Map retired Groq IDs to live ones. Keep Groq-hosted openai/ and qwen/ ids."""
        n = (name or "").strip()
        if not n:
            return fallback
        lowered = n.lower()
        if lowered in _GROQ_RETIRED_MODELS:
            return _GROQ_RETIRED_MODELS[lowered]
        if lowered.startswith(_GROQ_LIVE_PREFIXES):
            return n
        if "/" in n or lowered.endswith(":free"):
            return fallback
        return n

    @staticmethod
    def _coerce_anthropic_model(name: Optional[str], fallback: str) -> str:
        """Map retired Claude IDs and reject OpenRouter-style ids for the native Anthropic API."""
        n = (name or "").strip()
        if not n:
            return fallback
        lowered = n.lower()
        if "/" in n or lowered.endswith(":free"):
            return fallback
        return _ANTHROPIC_RETIRED_MODELS.get(lowered, n)

    @staticmethod
    def _collect_keys(*values: Optional[str]) -> List[str]:
        keys: List[str] = []
        seen = set()
        for raw in values:
            if not raw:
                continue
            for part in str(raw).split(","):
                k = part.strip()
                if k and k not in seen:
                    seen.add(k)
                    keys.append(k)
        return keys

    def get_openrouter_api_keys(self) -> List[str]:
        """Return deduplicated OpenRouter API keys across numbered and list env vars."""
        return self._collect_keys(
            self.OPENROUTER_API_KEY,
            self.OPENROUTER_API_KEY2,
            self.OPENROUTER_API_KEY3,
            self.OPENROUTER_API_KEYS,
        )

    def get_nvidia_api_keys(self) -> List[str]:
        """Return deduplicated NVIDIA API keys across numbered and list env vars."""
        return self._collect_keys(
            self.NVIDIA_API_KEY,
            self.NVIDIA_API_KEY2,
            self.NVIDIA_API_KEY3,
            self.NVIDIA_API_KEYS,
        )

    def get_configured_providers(self) -> List[str]:
        """Returns list of providers with available API keys."""
        configured = []
        if self.ANTHROPIC_API_KEY or self.CLAUDE_API_KEY:
            configured.append("anthropic")
        if self.OPENAI_API_KEY:
            configured.append("openai")
        if self.GEMINI_API_KEY or self.GOOGLE_API_KEY:
            configured.append("gemini")
        if self.GROQ_API_KEY:
            configured.append("groq")
        if self.get_openrouter_api_keys():
            configured.append("openrouter")
        if self.TOGETHER_API_KEY:
            configured.append("together")
        if self.get_nvidia_api_keys():
            configured.append("nvidia")
        if self.LLM_API_KEY:
            configured.append("custom")
        return configured

    def get_active_provider(self) -> str:
        """Determines active provider based on LLM_PROVIDER setting or available keys."""
        prov = (self.LLM_PROVIDER or "auto").lower().strip()
        if prov in ("togetherapi", "together.ai"):
            prov = "together"
        elif prov in ("nvidia", "nvidiaapi", "nim", "integrate.api.nvidia.com"):
            prov = "nvidia"

        if prov != "auto" and prov != "":
            if prov in ("local", "ollama", "lmstudio", "llamacpp"):
                return "local"
            return prov
            
        # Auto-selection priority: anthropic -> openai -> gemini -> groq -> openrouter -> together -> nvidia -> local -> custom
        if self.ANTHROPIC_API_KEY or self.CLAUDE_API_KEY:
            return "anthropic"
        if self.OPENAI_API_KEY:
            return "openai"
        if self.GEMINI_API_KEY or self.GOOGLE_API_KEY:
            return "gemini"
        if self.GROQ_API_KEY:
            return "groq"
        if self.OPENROUTER_API_KEY:
            return "openrouter"
        if self.TOGETHER_API_KEY:
            return "together"
        if self.NVIDIA_API_KEY:
            return "nvidia"
        if self.LOCAL_LLM_MODEL or self.LOCAL_LLM_MODEL_FAST or self.LOCAL_LLM_MODEL_REASONING:
            return "local"
        if self.LLM_API_KEY:
            return "custom"
        return "none"

    def get_llm_credentials(self, provider_override: Optional[str] = None) -> dict:
        """
        Resolves (api_key, base_url, model_fast, model_reasoning, provider_name).
        """
        provider = (provider_override or self.get_active_provider()).lower().strip()
        if provider in ("togetherapi", "together.ai"):
            provider = "together"
        elif provider in ("nvidia", "nvidiaapi", "nim", "integrate.api.nvidia.com"):
            provider = "nvidia"
        
        # 0. Anthropic Claude
        if provider in ["anthropic", "claude"]:
            api_key = self.ANTHROPIC_API_KEY or self.CLAUDE_API_KEY or self.LLM_API_KEY
            base_url = self.LLM_BASE_URL or "https://api.anthropic.com/v1"
            # Provider-specific Anthropic models always win over the global LLM_MODEL
            # override (which may be an OpenRouter id like org/model:free).
            fast_model = self._coerce_anthropic_model(
                self.ANTHROPIC_MODEL_FAST or self.ANTHROPIC_MODEL or self.LLM_MODEL_FAST or self.LLM_MODEL,
                ANTHROPIC_DEFAULT_FAST,
            )
            reasoning_model = self._coerce_anthropic_model(
                self.ANTHROPIC_MODEL_REASONING or self.ANTHROPIC_MODEL or self.LLM_MODEL_REASONING or self.LLM_MODEL,
                ANTHROPIC_DEFAULT_REASONING,
            )
            return {
                "provider": "anthropic",
                "display_name": "Anthropic Claude",
                "api_key": api_key,
                "base_url": base_url,
                "model_fast": fast_model,
                "model_reasoning": reasoning_model,
                "extra_headers": {
                    "anthropic-version": "2023-06-01",
                    "x-api-key": api_key or ""
                }
            }
            
        # 1. OpenAI (Native)
        elif provider == "openai":
            api_key = self.OPENAI_API_KEY or self.LLM_API_KEY
            base_url = self.LLM_BASE_URL or "https://api.openai.com/v1"
            model_override = self.OPENAI_MODEL or self.LLM_MODEL
            fast_model = self.OPENAI_MODEL_FAST or self.LLM_MODEL_FAST or model_override or "gpt-4.1-mini"
            reasoning_model = self.OPENAI_MODEL_REASONING or self.LLM_MODEL_REASONING or model_override or "gpt-4.1"
            return {
                "provider": "openai",
                "display_name": "OpenAI",
                "api_key": api_key,
                "base_url": base_url,
                "model_fast": fast_model,
                "model_reasoning": reasoning_model,
                "extra_headers": {}
            }

        # 2. Google Gemini
        elif provider in ["gemini", "google"]:
            api_key = self.GEMINI_API_KEY or self.GOOGLE_API_KEY or self.LLM_API_KEY
            base_url = self.LLM_BASE_URL or "https://generativelanguage.googleapis.com/v1beta/openai"
            model_override = self.GEMINI_MODEL or self.LLM_MODEL
            fast_model = self.GEMINI_MODEL_FAST or self.LLM_MODEL_FAST or model_override or "gemini-2.5-flash"
            reasoning_model = self.GEMINI_MODEL_REASONING or self.LLM_MODEL_REASONING or model_override or "gemini-2.5-pro"
            return {
                "provider": "gemini",
                "display_name": "Google Gemini",
                "api_key": api_key,
                "base_url": base_url,
                "model_fast": fast_model,
                "model_reasoning": reasoning_model,
                "extra_headers": {}
            }
            
        # 2. Groq
        elif provider == "groq":
            api_key = self.GROQ_API_KEY or self.LLM_API_KEY
            base_url = self.LLM_BASE_URL or "https://api.groq.com/openai/v1"
            model_override = self.LLM_MODEL or self.GROQ_MODEL
            fast_model = self._coerce_groq_model(
                self.GROQ_MODEL_FAST or self.LLM_MODEL_FAST or model_override,
                GROQ_DEFAULT_FAST,
            )
            reasoning_model = self._coerce_groq_model(
                self.GROQ_MODEL_REASONING or self.LLM_MODEL_REASONING or model_override,
                GROQ_DEFAULT_REASONING,
            )
            return {
                "provider": "groq",
                "display_name": "Groq LPU",
                "api_key": api_key,
                "base_url": base_url,
                "model_fast": fast_model,
                "model_reasoning": reasoning_model,
                "extra_headers": {}
            }
            
        # 3. OpenRouter
        elif provider == "openrouter":
            api_key = self.OPENROUTER_API_KEY or self.LLM_API_KEY
            base_url = self.LLM_BASE_URL or "https://openrouter.ai/api/v1"
            model_override = self.LLM_MODEL or self.OPENROUTER_MODEL
            fast_model = self.OPENROUTER_MODEL_FAST or self.LLM_MODEL_FAST or model_override or "openai/gpt-6-luna"
            reasoning_model = self.OPENROUTER_MODEL_REASONING or self.LLM_MODEL_REASONING or model_override or "anthropic/claude-sonnet-5.5"
            site_url = self.OPENROUTER_SITE_URL or "https://dristik.ai"
            site_name = self.OPENROUTER_SITE_NAME or "Dristik AI"
            return {
                "provider": "openrouter",
                "display_name": "OpenRouter",
                "api_key": api_key,
                "base_url": base_url,
                "model_fast": fast_model,
                "model_reasoning": reasoning_model,
                "extra_headers": {
                    "HTTP-Referer": site_url,
                    "X-Title": site_name
                }
            }
            
        # 4. NVIDIA NIM
        elif provider in ["nvidia", "nvidiaapi", "nim"]:
            api_key = self.NVIDIA_API_KEY or self.LLM_API_KEY
            base_url = self.LLM_BASE_URL or self.NVIDIA_BASE_URL or "https://integrate.api.nvidia.com/v1"
            model_override = self.LLM_MODEL or self.NVIDIA_MODEL
            fast_model = self.NVIDIA_MODEL_FAST or self.LLM_MODEL_FAST or model_override or "meta/llama-3.3-70b-instruct"
            reasoning_model = self.NVIDIA_MODEL_REASONING or self.LLM_MODEL_REASONING or model_override or "meta/llama-3.3-70b-instruct"
            return {
                "provider": "nvidia",
                "display_name": "NVIDIA NIM",
                "api_key": api_key,
                "base_url": base_url,
                "model_fast": fast_model,
                "model_reasoning": reasoning_model,
                "extra_headers": {}
            }

        # 4b. Local Self-Hosted LLM (Ollama / LM Studio / llama.cpp)
        elif provider in ("local", "ollama", "lmstudio", "llamacpp"):
            api_key = self.LOCAL_LLM_API_KEY or self.LLM_API_KEY or "local"
            base_url = self.LOCAL_LLM_BASE_URL or self.LLM_BASE_URL or "http://127.0.0.1:11434/v1"
            model_override = self.LOCAL_LLM_MODEL or self.LLM_MODEL
            fast_model = self.LOCAL_LLM_MODEL_FAST or model_override or self.LLM_MODEL_FAST or "qwen2.5:1.5b-instruct"
            reasoning_model = self.LOCAL_LLM_MODEL_REASONING or model_override or self.LLM_MODEL_REASONING or fast_model
            return {
                "provider": "local",
                "display_name": "Local LLM (Ollama / OpenAI-Compatible)",
                "api_key": api_key,
                "base_url": base_url,
                "model_fast": fast_model,
                "model_reasoning": reasoning_model,
                "extra_headers": {}
            }

        # 5. Together AI (or fallback default)
        else:
            api_key = self.TOGETHER_API_KEY or self.LLM_API_KEY
            base_url = self.LLM_BASE_URL or self.TOGETHER_BASE_URL or "https://api.together.xyz/v1"
            model_override = self.LLM_MODEL or self.TOGETHER_MODEL
            fast_model = self.LLM_MODEL_FAST or self.TOGETHER_MODEL_FAST or model_override or "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo"
            reasoning_model = self.LLM_MODEL_REASONING or self.TOGETHER_MODEL_REASONING or model_override or "meta-llama/Llama-3.3-70B-Instruct-Turbo"
            return {
                "provider": "together",
                "display_name": "Together AI",
                "api_key": api_key,
                "base_url": base_url,
                "model_fast": fast_model,
                "model_reasoning": reasoning_model,
                "extra_headers": {}
            }

    @property
    def has_active_llm_key(self) -> bool:
        creds = self.get_llm_credentials()
        return bool(creds.get("api_key") and creds["api_key"].strip())

    def llm_configuration_error(self) -> Optional[str]:
        """None when an enterprise audit can call the configured model.

        LLM_PROVIDER=nvidia is decided only by NVIDIA_API_KEY. A commented
        OpenRouter line, or an OpenRouter key that is unset, must not block it.
        """
        prov = (self.LLM_PROVIDER or "auto").lower().strip()
        if prov in ("nvidia", "nvidiaapi", "nim", "integrate.api.nvidia.com"):
            if (self.NVIDIA_API_KEY or self.LLM_API_KEY or "").strip():
                return None
            return "No NVIDIA API key configured. Set NVIDIA_API_KEY in backend/.env."
        if self.has_active_llm_key:
            return None
        active = self.get_active_provider()
        return (
            f"No LLM API key configured for active provider '{active}'. "
            "Set that provider's API key in backend/.env."
        )


def validate_production_configuration(settings_obj: Settings) -> None:
    """
    Production Startup Safety Check.
    Fails startup immediately if dangerous default secrets or mock configurations are active in production.
    """
    is_prod = settings_obj.ENVIRONMENT.lower() in ("production", "prod")

    # Fail closed: default secrets are only acceptable when the operator explicitly declared a
    # development environment. A server started with no ENVIRONMENT (e.g. a missing .env on a
    # production box) must not silently fall back to "development" with dev credentials.
    import os as _os
    environment_declared = "ENVIRONMENT" in getattr(settings_obj, "model_fields_set", set())
    uses_default_secrets = (
        settings_obj.AUTH_SECRET == "dristik-dev-secret-change-me"
        or settings_obj.SYSTEM_ADMIN_PASSWORD == "DristikAdmin1!"
    )
    if (
        uses_default_secrets
        and not environment_declared
        and not _os.environ.get("PYTEST_CURRENT_TEST")
        and _os.environ.get("DRISTIK_ALLOW_DEFAULT_SECRETS") != "1"
    ):
        raise RuntimeError(
            "CRITICAL SECURITY ERROR: Default AUTH_SECRET or SYSTEM_ADMIN_PASSWORD is in use and ENVIRONMENT is not set. "
            "Set ENVIRONMENT=development for local work, or configure real secrets."
        )

    if is_prod:
        if settings_obj.DEBUG:
            raise RuntimeError(
                "CRITICAL CONFIGURATION ERROR: DEBUG=True is forbidden in production. Set DEBUG=false."
            )
        if settings_obj.AUTH_SECRET == "dristik-dev-secret-change-me" or len(settings_obj.AUTH_SECRET) < 32:
            raise RuntimeError(
                "CRITICAL SECURITY ERROR: Default or weak AUTH_SECRET detected in production. Set a cryptographically random secret of at least 32 characters."
            )
        if settings_obj.SYSTEM_ADMIN_PASSWORD == "DristikAdmin1!":
            raise RuntimeError(
                "CRITICAL SECURITY ERROR: Default SYSTEM_ADMIN_PASSWORD detected in production. Set a secure password."
            )
        if not settings_obj.FRONTEND_URL.strip().lower().startswith("https://"):
            raise RuntimeError(
                "CRITICAL SECURITY ERROR: FRONTEND_URL must use HTTPS in production."
            )
        if not settings_obj.SSRF_PROTECTION_ENABLED:
            raise RuntimeError(
                "CRITICAL SECURITY ERROR: SSRF_PROTECTION_ENABLED must be True in production."
            )
        if settings_obj.CRAWL_CONCURRENCY < 1 or settings_obj.CRAWL_CONCURRENCY > 20:
            raise RuntimeError(
                "CRITICAL RESOURCE LIMIT ERROR: CRAWL_CONCURRENCY must be between 1 and 20."
            )
        if settings_obj.ALLOW_PAYMENT_TEST_MOCKS:
            raise RuntimeError(
                "CRITICAL DATA INTEGRITY ERROR: ALLOW_PAYMENT_TEST_MOCKS cannot be enabled in production."
            )
        if not settings_obj.PRODUCTION_DATA_INTEGRITY_MODE:
            raise RuntimeError(
                "CRITICAL DATA INTEGRITY ERROR: PRODUCTION_DATA_INTEGRITY_MODE must be True in production."
            )
        if not settings_obj.DATABASE_URL or not settings_obj.DATABASE_URL.strip():
            raise RuntimeError(
                "CRITICAL CONFIGURATION ERROR: DATABASE_URL cannot be empty "
                "in production."
            )
        if ":memory:" in settings_obj.DATABASE_URL:
            raise RuntimeError(
                "CRITICAL DATA INTEGRITY ERROR: In-memory database "
                "sqlite:///:memory: is forbidden in production."
            )


settings = Settings()
