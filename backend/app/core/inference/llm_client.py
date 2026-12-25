"""
Dristik AI Multi-Provider LLM Gateway Client
Unified HTTP client for OpenAI-compatible LLM inference across:
- Google Gemini (gemini-2.0-flash / gemini-1.5-flash via OpenAI endpoint)
- Groq (Ultra-fast LPU inference: Llama 3.3 70B / 3.1 8B / Qwen)
- OpenRouter (Multi-model aggregator: DeepSeek, Gemini, Llama)
- Together AI (Llama 3.3 70B / 3.1 8B Turbo)
Anthropic Claude uses the official anthropic SDK (Messages API).

Includes:
- Asynchronous Token-Bucket Rate Limiter (enforces TPM & RPM constraints)
- Exponential backoff with randomized jitter (2s up to 30s) on HTTP 429 & 503
- Multi-provider cascade (Groq -> Together -> OpenRouter -> Deterministic Fallback)
"""
import asyncio
import weakref
from contextlib import contextmanager
from contextvars import ContextVar
import copy
import hashlib
import itertools
import json
import logging
import random
import re
import threading
import time
from typing import Callable, Dict, Any, Optional, List, Tuple
import uuid
import httpx
from app.core.config import settings, Settings, ANTHROPIC_DEFAULT_FAST
from app.core.inference.pricing import extract_provider_cost

logger = logging.getLogger("dristik.llm_client")

_ACTIVE_TENANT_ID: ContextVar[str] = ContextVar("dristik_llm_tenant_id", default="__global__")
_BRAIN_RR_COUNTER = itertools.count()
_CORRELATION_ID: ContextVar[Optional[str]] = ContextVar("dristik_correlation_id", default=None)
_LIVE_LLM_SINK: ContextVar[Optional[Callable[[Dict[str, Any]], None]]] = ContextVar("dristik_live_llm_sink", default=None)
_LIVE_LLM_CTX: ContextVar[Optional[Dict[str, Any]]] = ContextVar("dristik_live_llm_ctx", default=None)

_MAX_PROMPT_TELEMETRY_CHARS = 24000
_MAX_OUTPUT_TELEMETRY_CHARS = 32000


class CircuitBreakerOpenError(RuntimeError):
    """Raised when a provider circuit breaker is open after consecutive failures."""


class ProviderCircuitBreaker:
    """Lightweight per-provider circuit breaker to prevent cascading stalls across concurrent audits."""

    def __init__(self, failure_threshold: int = 5, recovery_seconds: float = 30.0) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_seconds = recovery_seconds
        self._failures: Dict[str, int] = {}
        self._opened_until: Dict[str, float] = {}

    def check(self, provider: str) -> None:
        prov = (provider or "unknown").strip().lower()
        until = self._opened_until.get(prov, 0.0)
        now = time.monotonic()
        if until > now:
            raise CircuitBreakerOpenError(
                f"Provider '{prov}' circuit breaker is open for {until - now:.1f}s after repeated failures."
            )
        if until > 0.0:
            # Half-open: allow a probe call
            self._opened_until.pop(prov, None)

    def record_success(self, provider: str) -> None:
        prov = (provider or "unknown").strip().lower()
        self._failures.pop(prov, None)
        self._opened_until.pop(prov, None)

    def record_failure(self, provider: str) -> None:
        prov = (provider or "unknown").strip().lower()
        count = self._failures.get(prov, 0) + 1
        self._failures[prov] = count
        if count >= self.failure_threshold:
            self._opened_until[prov] = time.monotonic() + self.recovery_seconds
            logger.error(
                "[CircuitBreaker] Opened for provider '%s' (%d consecutive failures, cooldown %.0fs)",
                prov,
                count,
                self.recovery_seconds,
            )

    def longest_wait(self) -> float:
        """Seconds until every open breaker lets a probe through (0 when none is open)."""
        now = time.monotonic()
        return max([0.0, *(until - now for until in self._opened_until.values())])

    def reset(self, provider: Optional[str] = None) -> None:
        if provider is None:
            self._failures.clear()
            self._opened_until.clear()
        else:
            prov = provider.strip().lower()
            self._failures.pop(prov, None)
            self._opened_until.pop(prov, None)


provider_circuit_breaker = ProviderCircuitBreaker()


def get_correlation_id() -> Optional[str]:
    return _CORRELATION_ID.get()


@contextmanager
def use_correlation_id(correlation_id: Optional[str]):
    """Bind a distributed trace / correlation ID across async tasks, agents, and LLM calls."""
    cid = (correlation_id or "").strip() or f"corr_{uuid.uuid4().hex[:12]}"
    token = _CORRELATION_ID.set(cid)
    try:
        yield cid
    finally:
        _CORRELATION_ID.reset(token)


_LLM_OBSERVERS: List[Callable[[Dict[str, Any]], None]] = []


def register_llm_observer(observer: Callable[[Dict[str, Any]], None]) -> None:
    """Register a process-wide observer that receives every live LLM telemetry event (e.g. the pipeline trace)."""
    if observer not in _LLM_OBSERVERS:
        _LLM_OBSERVERS.append(observer)


def _emit_live_llm_event(payload: Dict[str, Any]) -> None:
    for observer in list(_LLM_OBSERVERS):
        try:
            observer(payload)
        except Exception:
            pass
    sink = _LIVE_LLM_SINK.get()
    if sink is None:
        return
    try:
        sink(payload)
    except Exception:
        # Telemetry must never interrupt an audit run.
        pass


@contextmanager
def use_live_llm_sink(sink: Optional[Callable[[Dict[str, Any]], None]]):
    """Bind a best-effort live telemetry sink for all LLM calls in the current async task tree."""
    token = _LIVE_LLM_SINK.set(sink)
    try:
        yield
    finally:
        _LIVE_LLM_SINK.reset(token)


@contextmanager
def use_live_llm_context(**fields: Any):
    """Attach phase/sub-phase/agent metadata to live LLM telemetry events in this scope."""
    prev = dict(_LIVE_LLM_CTX.get() or {})
    merged = {**prev, **{k: v for k, v in fields.items() if v is not None}}
    token = _LIVE_LLM_CTX.set(merged)
    try:
        yield
    finally:
        _LIVE_LLM_CTX.reset(token)


def get_active_tenant_id() -> str:
    return _ACTIVE_TENANT_ID.get() or "__global__"


@contextmanager
def use_tenant_context(tenant_id: Optional[str]):
    """Bind tenant/org isolation scope for LLM response caching in the current async task."""
    token = _ACTIVE_TENANT_ID.set(str(tenant_id or "__global__").strip() or "__global__")
    try:
        yield
    finally:
        _ACTIVE_TENANT_ID.reset(token)


def _wants_json_response(response_format: Any) -> bool:
    if response_format == "DEFAULT":
        return True
    return isinstance(response_format, dict) and response_format.get("type") in ("json_object", "json_schema")


import contextvars as _contextvars

# Set by report generation when REPORTS_VIA_BATCH is on: direct-Anthropic calls made inside this
# context go through the Message Batches API at half price instead of the live endpoint.
_REPORT_BATCH_MODE: "_contextvars.ContextVar[bool]" = _contextvars.ContextVar("report_batch_mode", default=False)


def report_batch_active() -> bool:
    return bool(_REPORT_BATCH_MODE.get()) and bool(getattr(settings, "REPORTS_VIA_BATCH", False))


class report_batch_mode:
    """Context manager: `with report_batch_mode(): ...` routes direct-Anthropic calls through batches."""

    def __enter__(self):
        self._token = _REPORT_BATCH_MODE.set(True)
        return self

    def __exit__(self, *exc):
        _REPORT_BATCH_MODE.reset(self._token)
        return False


async def _anthropic_via_batch(client: Any, kwargs: Dict[str, Any]) -> Any:
    """
    Submit one Messages request as a batch, poll until it ends, and return the Message.
    Returns None (caller falls back to a normal call) on any error or when
    REPORTS_BATCH_TIMEOUT_SECONDS passes; a timed-out batch is cancelled.
    """
    import uuid as _uuid

    params = {k: v for k, v in kwargs.items() if k != "extra_body"}
    params.update(kwargs.get("extra_body") or {})
    timeout_s = float(getattr(settings, "REPORTS_BATCH_TIMEOUT_SECONDS", 1800) or 1800)
    poll_s = float(getattr(settings, "REPORTS_BATCH_POLL_SECONDS", 20) or 20)
    custom_id = f"rpt-{_uuid.uuid4().hex[:16]}"
    batch_id = None
    try:
        batch = await client.messages.batches.create(requests=[{"custom_id": custom_id, "params": params}])
        batch_id = batch.id
        deadline = time.time() + timeout_s
        while getattr(batch, "processing_status", None) != "ended":
            if time.time() > deadline:
                logger.warning("[LLMClient][batch] %s not done after %.0fs; falling back to a live call.", batch_id, timeout_s)
                try:
                    await client.messages.batches.cancel(batch_id)
                except Exception:
                    pass
                return None
            await asyncio.sleep(poll_s)
            batch = await client.messages.batches.retrieve(batch_id)
        async for entry in await client.messages.batches.results(batch_id):
            if entry.custom_id == custom_id and getattr(entry.result, "type", None) == "succeeded":
                return entry.result.message
        logger.warning("[LLMClient][batch] %s ended without a successful result; falling back.", batch_id)
        return None
    except Exception as exc:
        logger.warning("[LLMClient][batch] batch submit/poll failed (%s); falling back to a live call.", exc)
        return None


def _batch_cost_usd(message: Any, model: str) -> Optional[float]:
    try:
        from app.core.inference.pricing import price_call

        usage = message.usage
        reads = getattr(usage, "cache_read_input_tokens", 0) or 0
        writes = getattr(usage, "cache_creation_input_tokens", 0) or 0
        quote = price_call(
            provider="anthropic",
            model=getattr(message, "model", None) or model,
            input_tokens=(getattr(usage, "input_tokens", 0) or 0) + reads + writes,
            output_tokens=getattr(usage, "output_tokens", 0) or 0,
            cache_read_tokens=reads,
            cache_write_tokens=writes,
        )
        return round(quote.cost_usd * 0.5, 8) if quote.cost_usd is not None else None
    except Exception:
        return None


def build_cached_user_content(user_prompt: str, cache_points: List[str]) -> Optional[List[Dict[str, Any]]]:
    """
    Split a user prompt into content blocks with a cache_control mark at the end of each cache
    point. Points must be nested prefixes of the prompt (shared part, then shared+task+evidence).
    Returns None when the points don't line up, so the caller sends the prompt unchanged.
    """
    text = user_prompt or ""
    points = [p for p in (cache_points or []) if p]
    if not points:
        return None
    blocks: List[Dict[str, Any]] = []
    consumed = 0
    for point in points:
        if not text.startswith(point) or len(point) <= consumed:
            return None
        piece = text[consumed:len(point)].strip("\n")
        if piece:
            blocks.append({"type": "text", "text": piece, "cache_control": {"type": "ephemeral"}})
        consumed = len(point)
    rest = text[consumed:].strip("\n")
    if rest:
        blocks.append({"type": "text", "text": rest})
    return blocks or None


_MODEL_DISCREPANCIES_SEEN: set = set()


def resolve_thinking_effort(capability: str) -> Optional[str]:
    """Return configured per-capability thinking effort ('low'|'medium'|'high') or None for provider default."""
    raw = getattr(settings, "LLM_EFFORT_OVERRIDES", "{}") or "{}"
    if isinstance(raw, dict):
        mapping = raw
    else:
        try:
            import json as _json
            mapping = _json.loads(str(raw))
        except Exception:
            return None
    if not isinstance(mapping, dict):
        return None
    val = str(mapping.get(capability) or "").strip().lower()
    return val if val in ("low", "medium", "high") else None


def build_strict_json_response_format(
    provider: str,
    model: str,
    json_schema: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Build strict JSON Schema response_format for providers/models that support it."""
    if not json_schema or not getattr(settings, "LLM_STRICT_SCHEMA", False):
        return None
    prov = (provider or "").lower()
    mod = (model or "").lower()
    if prov in ("openrouter", "openai") and any(
        k in mod for k in ("claude", "gpt-4", "gpt-5", "gpt-6", "gemini", "o1", "o3")
    ):
        return {
            "type": "json_schema",
            "json_schema": {
                "name": "dristik_structured_output",
                "strict": True,
                "schema": json_schema,
            },
        }
    return None


def _nvidia_reasoning_fields(
    model: str,
    response_format: Any,
    *,
    workload_tier: str = "fast",
) -> Dict[str, Any]:
    """Select NVIDIA Nemotron reasoning controls by workload tier.

    Tier 1 ('fast', default): preserves low-latency behavior (disables trace on JSON).
    Tier 2 ('analytical') & Tier 3 ('deep'): enables thinking via chat_template_kwargs
    only when NVIDIA_ENABLE_THINKING is explicitly opted in.
    """
    name = (model or "").lower()
    if "nemotron" not in name:
        return {}
    tier = (workload_tier or "fast").lower()
    if tier in ("analytical", "deep") and getattr(settings, "NVIDIA_ENABLE_THINKING", False):
        return {"chat_template_kwargs": {"enable_thinking": True}}
    # reasoning_effort is the documented control for fast-path calls.
    # Thinking stays off unless NVIDIA_ENABLE_THINKING is set (prose calls could spend the whole budget on the trace).
    if _wants_json_response(response_format) or not getattr(settings, "NVIDIA_ENABLE_THINKING", False):
        return {"reasoning_effort": "none"}
    return {"reasoning_effort": "low"}


def _coerce_message_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                parts.append(str(part.get("text") or part.get("content") or ""))
        return "".join(parts)
    return str(content)


def _looks_like_json_document(text: str) -> bool:
    stripped = re.sub(r"<think>[\s\S]*?</think>", "", text or "", flags=re.IGNORECASE).strip()
    if stripped.startswith("```"):
        stripped = re.sub(r"^```(?:json)?", "", stripped, flags=re.IGNORECASE).strip()
    return stripped.startswith("{") or stripped.startswith("[")


def assemble_completion_text(content: Any, reasoning: Any, *, wants_json: bool) -> str:
    """Prefer the final answer. A reasoning trace is not a JSON document."""
    answer = _coerce_message_text(content).strip()
    trace = _coerce_message_text(reasoning).strip()
    if not wants_json:
        return answer or trace
    if _looks_like_json_document(answer):
        return answer
    if _looks_like_json_document(trace):
        return trace
    return answer


def _connection_failure_detail(exc: BaseException) -> str:
    detail = str(exc).strip() or repr(exc)
    cause = exc.__cause__ or exc.__context__
    if cause is not None and cause is not exc:
        cause_detail = str(cause).strip() or repr(cause)
        return f"{type(exc).__name__}: {detail} ({type(cause).__name__}: {cause_detail})"
    return f"{type(exc).__name__}: {detail}"


class RateLimitException(Exception):
    def __init__(self, message: str, retry_after_seconds: float = 5.0):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class NonRetryableLLMError(Exception):
    """Errors that should NOT be retried (HTTP 400, 401, 403, 404, invalid auth, schema rejection)."""
    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


class TokenBucketRateLimiter:
    """
    Asynchronous token-bucket rate limiter that enforces both:
    - Requests Per Minute (RPM)
    - Tokens Per Minute (TPM)
    Prevents Groq/Together rate limit exhaustion during parallel specialist DAG executions.
    """
    def __init__(self, rpm: int = 30, tpm: int = 25000, min_rpm: int = 2, adaptive: bool = False):
        self.rpm = rpm
        self.max_rpm = rpm
        self.min_rpm = max(1, min(min_rpm, rpm))
        self.tpm = tpm
        # Adaptive mode: a provider 429 halves the request budget and pauses every caller
        # for a shared cool-down; successes earn the budget back one request at a time.
        # Without this, each task retried on its own and kept the provider's quota drained
        # (2026-12-04: ~90% of NVIDIA calls in one audit were 429s).
        self.adaptive = adaptive
        self.cooldown_until = 0.0
        self._success_streak = 0
        self.request_timestamps: List[float] = []
        self.token_history: List[Tuple[float, int]] = []
        self._lock = threading.Lock()  # shared by every event loop; never held across an await

    def penalize(self, retry_after: float = 0.0) -> None:
        """Called on a provider rate-limit response: shrink the budget and pause all callers."""
        if not self.adaptive:
            return
        now = time.time()
        # Concurrent requests often hit the same 429 burst: halve once per cool-down, not once per reply.
        new_rpm = self.rpm if now < self.cooldown_until else max(self.min_rpm, self.rpm // 2)
        pause = min(60.0, max(10.0, float(retry_after or 0.0)))
        if new_rpm != self.rpm or now + pause > self.cooldown_until:
            logger.warning(
                "[RateLimiter] Provider rate limit: budget %d -> %d req/min, all callers paused %.0fs",
                self.rpm, new_rpm, pause,
            )
        self.rpm = new_rpm
        self.cooldown_until = max(self.cooldown_until, now + pause)
        self._success_streak = 0

    def reward(self) -> None:
        """Called on a successful response: every 3 successes in a row add one request/min back."""
        if not self.adaptive or self.rpm >= self.max_rpm:
            return
        self._success_streak += 1
        if self._success_streak >= 3:
            self._success_streak = 0
            self.rpm = min(self.max_rpm, self.rpm + 1)

    async def acquire(self, estimated_tokens: int = 1200) -> None:
        """
        Wait if necessary until enough RPM and TPM capacity is available in sliding 60s window.
        """
        while True:
            with self._lock:
                now = time.time()
                window = 60.0
                cooldown_wait = max(0.0, self.cooldown_until - now)

                # Prune records older than 60s
                self.request_timestamps = [t for t in self.request_timestamps if now - t < window]
                self.token_history = [(t, tok) for t, tok in self.token_history if now - t < window]

                # Check RPM
                wait_rpm = 0.0
                if len(self.request_timestamps) >= self.rpm:
                    oldest_req = self.request_timestamps[0]
                    wait_rpm = max(0.05, (oldest_req + window) - now)

                # Check TPM
                current_tokens = sum(tok for _, tok in self.token_history)
                wait_tpm = 0.0
                if current_tokens + estimated_tokens > self.tpm and self.token_history:
                    accum = 0
                    for t, tok in self.token_history:
                        accum += tok
                        if (current_tokens - accum) + estimated_tokens <= self.tpm:
                            wait_tpm = max(0.05, (t + window) - now)
                            break
                    if wait_tpm == 0.0:
                        wait_tpm = max(0.05, (self.token_history[0][0] + window) - now)

                wait_sec = max(wait_rpm, wait_tpm, cooldown_wait)
                if wait_sec <= 0.01:
                    # Capacity available, reserve and break out
                    self.request_timestamps.append(now)
                    self.token_history.append((now, estimated_tokens))
                    return

            # Wait outside lock with slight randomized jitter
            jitter = random.uniform(0.1, 0.4)
            sleep_duration = min(30.0, wait_sec + jitter)
            logger.debug(
                "[RateLimiter] Throttling request for %.2fs to respect RPM=%d, TPM=%d",
                sleep_duration, self.rpm, self.tpm
            )
            await asyncio.sleep(sleep_duration)


# Global rate limiters per provider to coordinate across concurrent agent tasks
_GLOBAL_RATE_LIMITERS: Dict[str, TokenBucketRateLimiter] = {
    # Groq on-demand / free tier enforces strict 8,000 TPM limit on openai/gpt-oss-* models.
    "groq": TokenBucketRateLimiter(rpm=30, tpm=7500),
    "together": TokenBucketRateLimiter(rpm=60, tpm=50000),
    # 60k TPM admitted only ~6 evidence-sized calls a minute, so agents timed out queueing here.
    "nvidia": TokenBucketRateLimiter(rpm=getattr(settings, "NVIDIA_RPM", 30), tpm=getattr(settings, "NVIDIA_TPM", 250000), adaptive=True),
    "openrouter": TokenBucketRateLimiter(rpm=getattr(settings, "OPENROUTER_RPM", 300), tpm=getattr(settings, "OPENROUTER_TPM", 1000000)),
    "gemini": TokenBucketRateLimiter(rpm=60, tpm=100000),
    "anthropic": TokenBucketRateLimiter(rpm=getattr(settings, "ANTHROPIC_RPM", 15), tpm=getattr(settings, "ANTHROPIC_TPM", 40000)),
}

# Per-event-loop in-flight concurrency semaphores to avoid cross-loop binding issues
# (keyed by the loop itself, weakly, for the same reason as the HTTP clients below)
_PROVIDER_SEMAPHORES: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[str, asyncio.Semaphore]]" = weakref.WeakKeyDictionary()
_NO_LOOP_SEMAPHORES: Dict[str, asyncio.Semaphore] = {}
# Per-event-loop pooled HTTP clients (persistent keep-alive connections)
# Keyed by the event loop itself (weakly), not id(loop): ids are reused once a loop is collected,
# which would hand a new loop a client bound to a dead one.
_POOLED_HTTP_CLIENTS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient]" = weakref.WeakKeyDictionary()
_NO_LOOP_CLIENT: Dict[str, httpx.AsyncClient] = {}


def get_provider_semaphore(provider: str) -> asyncio.Semaphore:
    """Returns or lazily creates a per-loop asyncio.Semaphore for the specified provider."""
    prov = (provider or "unknown").lower()
    try:
        semaphores = _PROVIDER_SEMAPHORES.setdefault(asyncio.get_running_loop(), {})
    except RuntimeError:
        semaphores = _NO_LOOP_SEMAPHORES
    if prov not in semaphores:
        concurrency = getattr(settings, "LLM_MAX_CONCURRENCY", 2)
        if prov == "groq":
            # Groq free/on-demand tier has a strict 8,000 TPM limit. Serializing requests prevents 429 storms.
            concurrency = 1
        elif prov in ("anthropic", "claude"):
            concurrency = max(1, getattr(settings, "LLM_MAX_CONCURRENCY", 2))
        else:
            concurrency = max(concurrency, 4)
        semaphores[prov] = asyncio.Semaphore(concurrency)
    return semaphores[prov]


def _get_pooled_http_client() -> httpx.AsyncClient:
    """Return a shared keep-alive httpx.AsyncClient scoped to the active event loop."""
    try:
        loop: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    client = _POOLED_HTTP_CLIENTS.get(loop) if loop is not None else _NO_LOOP_CLIENT.get("client")
    if client is None or getattr(client, "is_closed", False):
        client = httpx.AsyncClient(
            limits=httpx.Limits(max_connections=30, max_keepalive_connections=15),
        )
        if loop is not None:
            _POOLED_HTTP_CLIENTS[loop] = client
        else:
            _NO_LOOP_CLIENT["client"] = client
    return client


async def close_pooled_http_clients() -> None:
    """Close pooled HTTP clients cleanly on shutdown."""
    clients = list(_POOLED_HTTP_CLIENTS.values()) + list(_NO_LOOP_CLIENT.values())
    _POOLED_HTTP_CLIENTS.clear()
    _NO_LOOP_CLIENT.clear()
    for client in clients:
        try:
            if not client.is_closed:
                await client.aclose()
        except Exception:
            pass


# Global in-memory exact-match response cache for idempotent LLM completions (tenant-scoped by key)
_RESPONSE_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_RESPONSE_CACHE_MAX_ENTRIES = 1000

# Short cooldown for fallback providers that return 401/403 (bad key or exhausted quota)
_FALLBACK_AUTH_COOLDOWN_SECONDS = 300.0
_FALLBACK_PROVIDER_COOLDOWN: Dict[str, float] = {}


def clear_response_cache() -> None:
    _RESPONSE_CACHE.clear()
    _FALLBACK_PROVIDER_COOLDOWN.clear()


def _get_cached_response(key: str) -> Optional[Dict[str, Any]]:
    ttl = float(getattr(settings, "LLM_CACHE_TTL_SECONDS", 3600))
    if key in _RESPONSE_CACHE:
        ts, data = _RESPONSE_CACHE[key]
        if time.time() - ts < ttl:
            res = copy.deepcopy(data)
            res["cached"] = True
            res["cache_hit"] = True
            res["latency_ms"] = 0.0
            res["provider_cost_usd"] = 0.0
            return res
        else:
            _RESPONSE_CACHE.pop(key, None)
    return None


def _put_cached_response(key: str, data: Dict[str, Any]) -> None:
    if not str(data.get("content") or "").strip() or data.get("stop_reason") in ("length", "max_tokens"):
        return  # an empty or cut-off answer must be asked again, not replayed for an hour
    now = time.time()
    if len(_RESPONSE_CACHE) >= _RESPONSE_CACHE_MAX_ENTRIES:
        # Prune oldest 20%
        oldest_keys = sorted(_RESPONSE_CACHE.keys(), key=lambda k: _RESPONSE_CACHE[k][0])[:200]
        for k in oldest_keys:
            _RESPONSE_CACHE.pop(k, None)
    _RESPONSE_CACHE[key] = (now, copy.deepcopy(data))


def _brain_pool_enabled(provider: str, provider_override: Optional[str]) -> bool:
    return bool(
        getattr(settings, "BRAIN_ROUND_ROBIN", False)
        and not provider_override
        and (provider or "").strip().lower() in ("openrouter", "nvidia", "nvidiaapi", "nim", "auto")
    )


def _brain_pool() -> List[Dict[str, Any]]:
    """Every configured OpenRouter and NVIDIA key, interleaved."""
    or_keys = settings.get_openrouter_api_keys()
    nv_keys = settings.get_nvidia_api_keys()
    or_model = settings.OPENROUTER_MODEL or "z-ai/glm-5.3:free"
    nv_model = settings.NVIDIA_MODEL or "moonshotai/kimi-k3.1-pro"
    nv_fallback = settings.NVIDIA_MODEL_FALLBACK or "thinkingmachines/inkling-2-small"
    or_headers = {
        "HTTP-Referer": settings.OPENROUTER_SITE_URL or "https://dristik.ai",
        "X-Title": settings.OPENROUTER_SITE_NAME or "Dristik AI",
    }
    nv_base = settings.NVIDIA_BASE_URL or "https://integrate.api.nvidia.com/v1"
    pool: List[Dict[str, Any]] = []
    # Interleave OpenRouter and NVIDIA slots so consecutive requests spread across both.
    for i in range(max(len(or_keys), len(nv_keys))):
        if i < len(or_keys):
            pool.append({
                "provider": "openrouter",
                "api_key": or_keys[i],
                "number": i + 1,
                "base_url": "https://openrouter.ai/api/v1",
                "headers": or_headers,
                "models": [or_model],
            })
        if i < len(nv_keys):
            nv_models = [nv_model]
            if nv_fallback and nv_fallback != nv_model:
                nv_models.append(nv_fallback)
            pool.append({
                "provider": "nvidia",
                "api_key": nv_keys[i],
                "number": i + 1,
                "base_url": nv_base,
                "headers": {},
                "models": nv_models,
            })
    return pool


def brain_pool_uses_nvidia() -> bool:
    return bool(getattr(settings, "BRAIN_ROUND_ROBIN", False) and settings.get_nvidia_api_keys())


# (provider, key, model) or (provider, key, "*") -> monotonic time until which the slot is left alone.
_SLOT_COOLDOWN: Dict[Tuple[str, str, str], float] = {}
_POOL_MAX_WAIT_SECONDS = 20.0


def _slot_wait(provider: str, key: str, model: str) -> float:
    until = max(_SLOT_COOLDOWN.get((provider, key, model), 0.0), _SLOT_COOLDOWN.get((provider, key, "*"), 0.0))
    return max(0.0, until - time.monotonic())


def _cool_down_slot(provider: str, key: str, model: str, exc: Exception) -> float:
    """Rest a failing slot so later calls do not each wait on it. Returns the seconds (0 = the request was at fault)."""
    status = getattr(exc, "status_code", None)
    if status is None:
        found = re.search(r"HTTP (\d{3})", str(exc))
        status = int(found.group(1)) if found else None
    scope = model
    if status in (400, 413):
        return 0.0
    if status in (401, 402, 403):
        seconds, scope = 600.0, "*"  # bad key or no credit left: no model works with it
    elif status == 404:
        seconds = 1800.0  # this key has no access to the model
    elif isinstance(exc, RateLimitException):
        seconds = min(max(float(exc.retry_after_seconds or 0), 20.0), 600.0)
    else:
        seconds = 60.0
    _SLOT_COOLDOWN[(provider, key, scope)] = time.monotonic() + seconds
    return seconds


class LLMClient:
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: Optional[int] = None,
        provider: Optional[str] = None
    ):
        prov = provider or settings.get_active_provider()
        creds = settings.get_llm_credentials(provider_override=prov)
        self.provider = creds.get("provider", "together")
        self.api_key = api_key or creds.get("api_key")
        self.base_url = (base_url or creds.get("base_url", "https://api.together.xyz/v1")).rstrip("/")
        self.model = creds.get("model_fast") or creds.get("model_reasoning") or ""
        self.timeout = timeout or settings.LLM_TIMEOUT_SECONDS
        self.extra_headers = creds.get("extra_headers", {})

    def _extract_retry_after(self, response: httpx.Response, err_msg: str) -> float:
        """Extracts seconds to wait from Retry-After header or error message text."""
        # 1. Header check
        retry_header = response.headers.get("Retry-After") or response.headers.get("retry-after")
        if retry_header:
            try:
                return float(retry_header)
            except ValueError:
                pass

        # 2. Regex check for 'try again in Xs' or 'in X.Xs'
        match = re.search(r"try again in ([\d\.]+)s", err_msg, re.IGNORECASE)
        if match:
            try:
                return float(match.group(1))
            except ValueError:
                pass

        match_ms = re.search(r"try again in ([\d\.]+)ms", err_msg, re.IGNORECASE)
        if match_ms:
            try:
                return float(match_ms.group(1)) / 1000.0
            except ValueError:
                pass

        return 5.0

    async def _generate_anthropic(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
        timeout: Optional[int] = None,
        api_key: Optional[str] = None,
        user_shared_prefix: Optional[str] = None,
        json_schema: Optional[Dict[str, Any]] = None,
        thinking_effort: Optional[str] = None,
        user_cache_points: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Native Anthropic Messages API via the official SDK.

        ``api_key`` must be the Anthropic key resolved for this attempt; in a fallback
        cascade ``self.api_key`` belongs to the primary provider and is wrong here.
        """
        import anthropic

        call_timeout = timeout or self.timeout
        # max_retries=0 disables SDK's internal sub-second retry storm so LLMClient coordinates retries with true backoff
        client = anthropic.AsyncAnthropic(
            api_key=api_key or self.api_key,
            timeout=float(call_timeout),
            max_retries=0,
        )
        prompt_caching = bool(getattr(settings, "LLM_PROMPT_CACHING", False))
        user_content: Any = user_prompt or " "
        if prompt_caching:
            blocks = build_cached_user_content(user_prompt, user_cache_points or ([user_shared_prefix] if user_shared_prefix else []))
            if blocks:
                user_content = blocks

        kwargs: Dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": user_content}],
        }
        if system_prompt and system_prompt.strip():
            kwargs["system"] = [
                {
                    "type": "text",
                    "text": system_prompt,
                    "cache_control": {"type": "ephemeral"},
                }
            ]

        # Anthropic SDK 1.6.0+: 'temperature' and 'output_config' are passed via extra_body
        extra_body: Dict[str, Any] = {}
        if temperature is not None:
            extra_body["temperature"] = float(temperature)
        if json_schema and getattr(settings, "LLM_STRICT_SCHEMA", False):
            extra_body["output_config"] = {
                "format": {"type": "json_schema", "schema": json_schema}
            }
        if thinking_effort in ("low", "medium", "high"):
            extra_body.setdefault("output_config", {})["effort"] = thinking_effort
        if extra_body:
            kwargs["extra_body"] = extra_body

        start_time = time.time()
        logger.info(
            "[LLMClient][anthropic] Sending request: model='%s', max_tokens=%d, prompt_chars=%d",
            model, max_tokens, len(user_prompt or "")
        )
        message = None
        if report_batch_active():
            message = await _anthropic_via_batch(client, kwargs)
        batched = message is not None
        try:
            if message is None:
                message = await client.messages.create(**kwargs)
        except anthropic.RateLimitError as e:
            err_msg = str(e)
            retry_sec = 5.0
            if getattr(e, "response", None) is not None:
                retry_sec = self._extract_retry_after(e.response, err_msg)
            logger.warning("[LLMClient][anthropic] HTTP 429 RateLimitError (retry_after=%.1fs): %s", retry_sec, err_msg)
            raise RateLimitException(
                f"LLM Provider 'anthropic' returned HTTP 429 (Rate Limit): {err_msg}",
                retry_after_seconds=retry_sec,
            )
        except (anthropic.BadRequestError, anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.NotFoundError) as e:
            status_code = getattr(e, "status_code", 400)
            err_msg = getattr(e, "message", None) or str(e)
            logger.error("[LLMClient][anthropic] HTTP %s non-retryable error for model '%s': %s", status_code, model, err_msg)
            raise NonRetryableLLMError(f"Anthropic returned non-retryable HTTP {status_code}: {err_msg}", status_code=status_code)
        except anthropic.APIStatusError as e:
            status_code = getattr(e, "status_code", 500)
            err_msg = getattr(e, "message", None) or str(e)
            if status_code in (500, 502, 503, 504, 529):
                logger.warning("[LLMClient][anthropic] Transient server error HTTP %s: %s", status_code, err_msg)
                raise RateLimitException(f"Anthropic server returned HTTP {status_code}: {err_msg}", retry_after_seconds=3.0)
            logger.error("[LLMClient][anthropic] HTTP %s error for model '%s': %s", status_code, model, err_msg)
            raise NonRetryableLLMError(f"Anthropic returned HTTP {status_code}: {err_msg}", status_code=status_code)
        except anthropic.APIConnectionError as e:
            logger.warning("[LLMClient][anthropic] Connection error: %s", str(e))
            raise RuntimeError(f"Connection failed to LLM endpoint (anthropic): {str(e)}")
        finally:
            await client.close()

        content = "".join(
            block.text for block in message.content if getattr(block, "type", None) == "text"
        )
        usage = message.usage
        latency_ms = (time.time() - start_time) * 1000
        logger.info(
            "[LLMClient][anthropic] Success: model='%s', latency=%.1fms, in_tokens=%d, out_tokens=%d",
            getattr(message, "model", None) or model,
            latency_ms,
            getattr(usage, "input_tokens", 0) or 0,
            getattr(usage, "output_tokens", 0) or 0,
        )
        return {
            "content": content,
            # Anthropic's input_tokens excludes cached tokens; report the total like OpenAI-style
            # usage so pricing can split it into uncached, cache-read and cache-write parts.
            "input_tokens": (getattr(usage, "input_tokens", 0) or 0)
            + (getattr(usage, "cache_read_input_tokens", 0) or 0)
            + (getattr(usage, "cache_creation_input_tokens", 0) or 0),
            "output_tokens": getattr(usage, "output_tokens", 0) or 0,
            "thinking_tokens": getattr(usage, "thinking_tokens", 0) or 0,
            "cache_read_tokens": getattr(usage, "cache_read_input_tokens", 0) or 0,
            "cache_write_tokens": getattr(usage, "cache_creation_input_tokens", 0) or 0,
            "latency_ms": latency_ms,
            "model": getattr(message, "model", None) or model,
            "provider": self.provider,
            "stop_reason": getattr(message, "stop_reason", None),
            "batch": batched,
            # Message Batches bill at 50% of list price.
            "provider_cost_usd": _batch_cost_usd(message, model) if batched else extract_provider_cost("anthropic", message),
        }

    async def _single_chat_completion(
        self,
        provider: str,
        base_url: str,
        api_key: str,
        extra_headers: Dict[str, str],
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int = 3000,
        response_format: Any = "DEFAULT",
        timeout: Optional[int] = None,
        user_shared_prefix: Optional[str] = None,
        json_schema: Optional[Dict[str, Any]] = None,
        thinking_effort: Optional[str] = None,
        user_cache_points: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Executes a single HTTP chat completion against an OpenAI-compatible endpoint."""
        endpoint = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            **extra_headers
        }
        prompt_caching = bool(getattr(settings, "LLM_PROMPT_CACHING", False))
        user_msg_content: Any = user_prompt
        sticky_cache_provider = False
        # cache_control marks are honoured for Anthropic models; other providers cache automatically.
        if prompt_caching and provider == "openrouter" and "claude" in (model or "").lower():
            blocks = build_cached_user_content(user_prompt, user_cache_points or ([user_shared_prefix] if user_shared_prefix else []))
            if blocks:
                user_msg_content = blocks
                sticky_cache_provider = True

        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_msg_content}
            ],
            "temperature": temperature,
            "max_tokens": max_tokens
        }
        if provider == "openrouter":
            only_providers = [
                p.strip()
                for p in str(getattr(settings, "OPENROUTER_PROVIDER_ONLY", None) or "").split(",")
                if p.strip()
            ]
            if only_providers:
                payload["provider"] = {
                    "only": only_providers,
                    "allow_fallbacks": bool(getattr(settings, "OPENROUTER_ALLOW_FALLBACKS", True)),
                }
            elif sticky_cache_provider:
                # Each OpenRouter provider (Anthropic, Bedrock, Vertex, Azure) keeps its own cache, so a
                # follow-up turn routed elsewhere misses it. Prefer one provider; fallbacks stay on.
                order = [p.strip() for p in str(getattr(settings, "OPENROUTER_CLAUDE_PROVIDER_ORDER", "Anthropic") or "").split(",") if p.strip()]
                if order:
                    payload["provider"] = {"order": order, "allow_fallbacks": True}
        strict_fmt = build_strict_json_response_format(provider, model, json_schema)
        if strict_fmt is not None:
            payload["response_format"] = strict_fmt
        elif response_format == "DEFAULT":
            payload["response_format"] = {"type": "json_object"}
        elif response_format is not None:
            payload["response_format"] = response_format
        if provider == "openrouter":
            effort = thinking_effort or str(getattr(settings, "OPENROUTER_REASONING_EFFORT", None) or "").strip().lower()
            if effort in ("low", "medium", "high"):
                payload["reasoning"] = {"effort": effort}
                # Reasoning shares the output budget with the visible answer; reserve >= 2000 tokens.
                payload["max_tokens"] = max(int(payload.get("max_tokens") or 0), 2000)
        if provider in ("nvidia", "nvidiaapi", "nim"):
            workload_tier = extra_headers.pop("X-Dristik-Workload-Tier", "fast") if isinstance(extra_headers, dict) else "fast"
            payload.update(_nvidia_reasoning_fields(model, response_format, workload_tier=workload_tier))
            if workload_tier == "deep" and getattr(settings, "NVIDIA_ENABLE_THINKING", False):
                deep_budget = int(getattr(settings, "NVIDIA_DEEP_ANALYSIS_MAX_TOKENS", 16384) or 16384)
                payload["max_tokens"] = max(int(payload.get("max_tokens") or 0), deep_budget)
        else:
            workload_tier = "fast"

        use_nvidia_stream = (
            provider in ("nvidia", "nvidiaapi", "nim")
            and getattr(settings, "NVIDIA_STREAMING", False)
            and workload_tier in ("analytical", "deep")
        )

        _msgs = payload.get("messages") or []
        _input_chars = sum(len(str(m.get("content") or "")) for m in _msgs if isinstance(m, dict))
        _last_user = next(
            (str(m.get("content") or "") for m in reversed(_msgs) if isinstance(m, dict) and m.get("role") == "user"),
            str(_msgs[-1].get("content") or "") if _msgs and isinstance(_msgs[-1], dict) else "",
        )
        _input_preview = _last_user[:400].replace("\n", "\\n")
        logger.info(
            "[LLMClient] Calling %s endpoint (model: '%s', tier: '%s', stream: %s, messages: %d, input_chars: %d, max_tokens: %s) | input_preview: %s",
            provider,
            model,
            workload_tier,
            use_nvidia_stream,
            len(_msgs),
            _input_chars,
            payload.get("max_tokens"),
            _input_preview or "<EMPTY>",
        )
        start_time = time.time()
        call_timeout = timeout or self.timeout

        client = _get_pooled_http_client()
        try:
            if use_nvidia_stream:
                import json as _json
                stream_payload = {**payload, "stream": True, "stream_options": {"include_usage": True}}
                stream_headers = {**headers, "Accept": "text/event-stream"}
                visible_parts: List[str] = []
                returned_model_s: Optional[str] = None
                finish_reason_s: Optional[str] = None
                usage_s: Dict[str, Any] = {}
                stream_done = False
                async with client.stream("POST", endpoint, json=stream_payload, headers=stream_headers, timeout=call_timeout) as response:
                    if response.status_code != 200:
                        err_text = (await response.aread()).decode("utf-8", errors="replace")
                        if response.status_code in (429, 503, 529):
                            raise RateLimitException(f"LLM Provider '{provider}' returned HTTP {response.status_code}: {err_text}", retry_after_seconds=3.0)
                        if response.status_code in (400, 401, 403, 404, 413):
                            raise NonRetryableLLMError(f"LLM Provider '{provider}' returned non-retryable HTTP {response.status_code}: {err_text}", status_code=response.status_code)
                        raise RuntimeError(f"LLM Provider '{provider}' returned HTTP {response.status_code}: {err_text}")
                    async for line in response.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        chunk_str = line[5:].strip()
                        if chunk_str == "[DONE]":
                            stream_done = True
                            break
                        try:
                            chunk = _json.loads(chunk_str)
                        except Exception:
                            continue
                        if not returned_model_s and chunk.get("model"):
                            returned_model_s = chunk["model"]
                        if chunk.get("usage"):
                            usage_s = chunk["usage"]
                        for ch in chunk.get("choices") or []:
                            delta = ch.get("delta") or {}
                            if delta.get("content"):
                                visible_parts.append(delta["content"])
                            if ch.get("finish_reason"):
                                finish_reason_s = ch["finish_reason"]
                if not stream_done:
                    logger.warning("[LLMClient] NVIDIA stream ended before [DONE] (model: '%s', finish_reason: '%s')", model, finish_reason_s)
                data = {
                    "model": returned_model_s or model,
                    "choices": [{"message": {"content": "".join(visible_parts)}, "finish_reason": finish_reason_s}],
                    "usage": usage_s,
                }
            else:
                response = await client.post(endpoint, json=payload, headers=headers, timeout=call_timeout)

                # HTTP 429 Rate Limit
                if response.status_code == 429:
                    err_text = response.text
                    try:
                        err_json = response.json()
                        err_msg = err_json.get("error", {}).get("message", err_text)
                    except Exception:
                        err_msg = err_text
                    retry_sec = self._extract_retry_after(response, err_msg)
                    raise RateLimitException(
                        f"LLM Provider '{provider}' returned HTTP 429 (Rate Limit): {err_msg}",
                        retry_after_seconds=retry_sec
                    )

                # HTTP 503 Service Unavailable / Overloaded
                if response.status_code == 503:
                    err_text = response.text
                    raise RateLimitException(
                        f"LLM Provider '{provider}' returned HTTP 503 (Overloaded): {err_text}",
                        retry_after_seconds=3.0
                    )

                # Drop request fields this endpoint does not accept, then retry once.
                if response.status_code == 400:
                    err_lower = response.text.lower()
                    dropped = False
                    if "response_format" in err_lower or "json_object" in err_lower:
                        payload.pop("response_format", None)
                        dropped = True
                    if "reasoning_effort" in err_lower:
                        payload.pop("reasoning_effort", None)
                        if _wants_json_response(response_format):
                            payload["chat_template_kwargs"] = {"enable_thinking": False}
                        else:
                            payload["chat_template_kwargs"] = {
                                "enable_thinking": True,
                                "low_effort": True,
                            }
                        dropped = True
                    elif any(token in err_lower for token in ("chat_template_kwargs", "enable_thinking", "low_effort")):
                        payload.pop("chat_template_kwargs", None)
                        dropped = True
                    if dropped:
                        response = await client.post(endpoint, json=payload, headers=headers, timeout=call_timeout)

                if response.status_code != 200:
                    err_text = response.text
                    try:
                        err_json = response.json()
                        err_msg = err_json.get("error", {}).get("message", err_text)
                    except Exception:
                        err_msg = err_text
                    logger.error(
                        "[LLMClient] Provider '%s' returned HTTP %d for model '%s': %s",
                        provider, response.status_code, model, err_msg
                    )
                    if response.status_code in (400, 401, 403, 404, 413):
                        raise NonRetryableLLMError(
                            f"LLM Provider '{provider}' returned non-retryable HTTP {response.status_code}: {err_msg}",
                            status_code=response.status_code,
                        )
                    if response.status_code in (429, 503, 529):
                        retry_sec = self._extract_retry_after(response, err_msg)
                        raise RateLimitException(
                            f"LLM Provider '{provider}' returned HTTP {response.status_code}: {err_msg}",
                            retry_after_seconds=retry_sec,
                        )
                    raise RuntimeError(
                        f"LLM Provider '{provider}' returned HTTP {response.status_code}: {err_msg}"
                    )
                data = response.json()
        except httpx.RequestError as e:
            raise RuntimeError(
                f"Connection failed to LLM endpoint ({provider}): {_connection_failure_detail(e)}"
            ) from e

        returned_model = data.get("model")
        if returned_model and returned_model != model:
            # Gateways often answer with an internal alias; one warning per pair is enough.
            pair = (provider, model, returned_model)
            if pair not in _MODEL_DISCREPANCIES_SEEN:
                _MODEL_DISCREPANCIES_SEEN.add(pair)
                logger.warning(
                    "[LLMClient] Provider '%s' model ID discrepancy: requested='%s' returned='%s' "
                    "(logged once per process; check the served model supports the inputs you send, e.g. images)",
                    provider, model, returned_model,
                )

        if not data.get("choices"):
            # Gateways such as OpenRouter report an upstream failure as HTTP 200 with an error body.
            error = data.get("error")
            detail = error.get("message") if isinstance(error, dict) else error
            raise RuntimeError(f"LLM Provider '{provider}' returned no answer: {detail or 'no choices in the response'}")
        choice = data["choices"][0]
        msg = choice.get("message", {}) or {}
        content = assemble_completion_text(
            msg.get("content"),
            msg.get("reasoning_content") or msg.get("reasoning"),
            wants_json=_wants_json_response(response_format),
        )
        usage = data.get("usage", {}) or {}
        completion_details = usage.get("completion_tokens_details") or {}
        prompt_details = usage.get("prompt_tokens_details") or {}
        thinking_tokens = int(
            (completion_details.get("reasoning_tokens") if isinstance(completion_details, dict) else 0)
            or usage.get("reasoning_tokens")
            or 0
        )
        cache_read_tokens = int(
            (prompt_details.get("cached_tokens") if isinstance(prompt_details, dict) else 0)
            or usage.get("cache_read_input_tokens")
            or 0
        )
        cache_write_tokens = int(
            (prompt_details.get("cache_write_tokens") if isinstance(prompt_details, dict) else 0)
            or usage.get("cache_creation_input_tokens")
            or 0
        )
        latency_ms = (time.time() - start_time) * 1000
        _output_str = str(content or "")
        _output_preview = _output_str[:600].replace("\n", "\\n")
        logger.info(
            "[LLMClient] Response from %s (model: '%s', finish_reason: '%s', latency_ms: %.0f, in_tokens: %s, out_tokens: %s, content_chars: %d) | output_preview: %s",
            provider,
            data.get("model") or model,
            choice.get("finish_reason"),
            latency_ms,
            usage.get("prompt_tokens", 0),
            usage.get("completion_tokens", 0),
            len(_output_str),
            _output_preview or "<EMPTY>",
        )
        return {
            "content": content,
            "input_tokens": usage.get("prompt_tokens", 0),
            "output_tokens": usage.get("completion_tokens", 0),
            "thinking_tokens": thinking_tokens,
            "cache_read_tokens": cache_read_tokens,
            "cache_write_tokens": cache_write_tokens,
            "latency_ms": latency_ms,
            "model": data.get("model") or model,
            "provider": provider,
            "stop_reason": choice.get("finish_reason"),
            "provider_cost_usd": extract_provider_cost(provider, data),
        }

    async def generate_chat_completion(self, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        """Every platform model call passes here: the organisation's AI budget is checked first and the call is recorded
        in the AI ledger (app.data_platform.ai_ledger) with tokens, cost and the feature/execution it served."""
        from app.data_platform import ai_ledger

        ai_ledger.check_budget()
        model = kwargs.get("model") or (args[0] if args else None)
        system_prompt = kwargs.get("system_prompt") if "system_prompt" in kwargs else (args[1] if len(args) > 1 else "")
        user_prompt = kwargs.get("user_prompt") if "user_prompt" in kwargs else (args[2] if len(args) > 2 else "")
        provider = kwargs.get("provider_override") or self.provider
        temperature = kwargs.get("temperature", args[3] if len(args) > 3 else 0.2)
        max_tokens = kwargs.get("max_tokens", args[4] if len(args) > 4 else 3000)

        call_id = f"llm_{uuid.uuid4().hex[:10]}"
        started_wall = time.time()
        ctx = dict(_LIVE_LLM_CTX.get() or {})
        corr_id = get_correlation_id()
        # The shared key pool rests failing keys one by one; a single breaker would shut out the healthy ones too.
        pooled = _brain_pool_enabled(str(self.provider or "groq"), kwargs.get("provider_override"))
        if not pooled:
            provider_circuit_breaker.check(str(provider or ""))
        _emit_live_llm_event({
            "event_type": "llm_call.started",
            "call_id": call_id,
            "correlation_id": corr_id,
            "phase_id": ctx.get("phase_id"),
            "sub_phase_id": ctx.get("sub_phase_id"),
            "agent_id": ctx.get("agent_id"),
            "agent_name": ctx.get("agent_name"),
            "provider": str(provider or ""),
            "model": str(model or ""),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "system_prompt": str(system_prompt or "")[:_MAX_PROMPT_TELEMETRY_CHARS],
            "user_prompt": str(user_prompt or "")[:_MAX_PROMPT_TELEMETRY_CHARS],
            "started_at": started_wall,
        })
        try:
            resp = await self._generate_chat_completion_impl(*args, **kwargs)
        except Exception as exc:
            # A rejected request (bad schema, prompt too long) says nothing about the provider's health.
            if not pooled and not (isinstance(exc, NonRetryableLLMError) and exc.status_code in (400, 413)):
                provider_circuit_breaker.record_failure(str(provider or ""))
            ai_ledger.record_router_response({}, error=exc, model=model, provider=provider)
            _emit_live_llm_event({
                "event_type": "llm_call.failed",
                "call_id": call_id,
                "correlation_id": corr_id,
                "phase_id": ctx.get("phase_id"),
                "sub_phase_id": ctx.get("sub_phase_id"),
                "agent_id": ctx.get("agent_id"),
                "agent_name": ctx.get("agent_name"),
                "provider": str(provider or ""),
                "model": str(model or ""),
                "duration_ms": int((time.time() - started_wall) * 1000),
                "error": str(exc)[:1000],
            })
            raise
        if not (isinstance(resp, dict) and resp.get("cache_hit")):
            provider_circuit_breaker.record_success(str((resp.get("provider") if isinstance(resp, dict) else None) or provider or ""))
        if isinstance(resp, dict):
            ai_ledger.record_router_response(resp, model=model, provider=provider)
            tokens_in, tokens_out = int(resp.get("input_tokens") or 0), int(resp.get("output_tokens") or 0)
            _emit_live_llm_event({
                "event_type": "llm_call.completed",
                "call_id": call_id,
                "correlation_id": corr_id,
                "phase_id": ctx.get("phase_id"),
                "sub_phase_id": ctx.get("sub_phase_id"),
                "agent_id": ctx.get("agent_id"),
                "agent_name": ctx.get("agent_name"),
                "provider": str(resp.get("provider") or provider or ""),
                "model": str(resp.get("model") or model or ""),
                "thinking": str(resp.get("reasoning") or "")[:_MAX_OUTPUT_TELEMETRY_CHARS],
                "content": str(resp.get("content") or "")[:_MAX_OUTPUT_TELEMETRY_CHARS],
                "prompt_tokens": tokens_in,
                "completion_tokens": tokens_out,
                "total_tokens": tokens_in + tokens_out,
                "duration_ms": int((time.time() - started_wall) * 1000),
            })
        return resp

    async def _generate_chat_completion_impl(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int = 3000,
        response_format: Any = "DEFAULT",
        timeout: Optional[int] = None,
        provider_override: Optional[str] = None,
        user_shared_prefix: Optional[str] = None,
        json_schema: Optional[Dict[str, Any]] = None,
        thinking_effort: Optional[str] = None,
        user_cache_points: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Calls chat completion endpoint with token-bucket rate limiting, exponential backoff
        with randomized jitter on HTTP 429/503, and multi-provider cascade fallback:
        Primary (e.g. Groq) -> Fallback 1 (Anthropic/Together) -> Fallback 2 (OpenRouter).
        """
        # Determine candidate provider sequence for cascade
        primary_prov = (provider_override or self.provider or "groq").strip().lower()
        tenant_scope = get_active_tenant_id()

        # Check tenant-scoped exact-match cache for idempotent completions (temperature <= 0.2)
        cache_key = None
        if temperature <= 0.2 and getattr(settings, "ENABLE_LLM_RESPONSE_CACHE", True):
            cache_payload = (
                f"{tenant_scope}:{primary_prov}:{model}:{system_prompt}:{user_prompt}:{temperature}:{str(response_format)}"
                f":{max_tokens}:{thinking_effort}:{json.dumps(json_schema, sort_keys=True, default=str)}"
            )
            cache_key = hashlib.sha256(cache_payload.encode("utf-8")).hexdigest()
            cached_resp = _get_cached_response(cache_key)
            if cached_resp is not None:
                logger.debug("[LLMClient] Response cache HIT for tenant '%s' model '%s' (hash: %s...)", tenant_scope, model, cache_key[:12])
                return cached_resp

        cascade_chain: List[str] = [primary_prov]

        # Brain round-robin pool: rotate across all configured OpenRouter and NVIDIA key slots
        # with NO external backup providers. NVIDIA slots try NVIDIA_MODEL_FALLBACK once on the
        # same key before failing over to the next slot in the pool.
        if _brain_pool_enabled(primary_prov, provider_override):
            pool = _brain_pool()
            if pool:
                start_idx = next(_BRAIN_RR_COUNTER) % len(pool)
                rotated = pool[start_idx:] + pool[:start_idx]
                attempts = [(slot, m) for slot in rotated for m in slot["models"]]
                ready = [a for a in attempts if not _slot_wait(a[0]["provider"], a[0]["api_key"], a[1])]
                if not ready:
                    # Every slot is resting. Wait for the first one to come back rather than fail the caller.
                    soonest = min(attempts, key=lambda a: _slot_wait(a[0]["provider"], a[0]["api_key"], a[1]))
                    await asyncio.sleep(min(_slot_wait(soonest[0]["provider"], soonest[0]["api_key"], soonest[1]), _POOL_MAX_WAIT_SECONDS))
                    ready = [soonest]
                rr_last_error: Optional[Exception] = None
                for slot, s_model in ready:
                    s_prov, s_key = slot["provider"], slot["api_key"]
                    if rr_last_error is not None and _slot_wait(s_prov, s_key, s_model):
                        continue  # the key was rejected on its previous model
                    call_timeout = timeout or self.timeout
                    if s_prov == "nvidia":
                        call_timeout = max(call_timeout, int(getattr(settings, "NVIDIA_MIN_CALL_TIMEOUT_SECONDS", 120)))
                    try:
                        async with get_provider_semaphore(s_prov):
                            res = await self._single_chat_completion(
                                provider=s_prov,
                                base_url=slot["base_url"],
                                api_key=s_key,
                                extra_headers=slot["headers"],
                                model=s_model,
                                system_prompt=system_prompt,
                                user_prompt=user_prompt,
                                temperature=temperature,
                                max_tokens=max_tokens,
                                response_format=response_format,
                                timeout=call_timeout,
                                user_shared_prefix=user_shared_prefix,
                                json_schema=json_schema,
                                thinking_effort=thinking_effort,
                                user_cache_points=user_cache_points,
                            )
                        if cache_key and res:
                            _put_cached_response(cache_key, res)
                        return res
                    except Exception as exc:
                        rr_last_error = exc
                        rest = _cool_down_slot(s_prov, s_key, s_model, exc)
                        logger.warning(
                            "[LLMClient][RR] %s key #%d model=%s failed: %s (%s). Resting it for %.0fs.",
                            s_prov, slot["number"], s_model, exc, type(exc).__name__, rest,
                        )
                if isinstance(rr_last_error, (RateLimitException, NonRetryableLLMError)):
                    raise rr_last_error
                raise RuntimeError(f"All round-robin LLM slots failed. Last error: {rr_last_error}")

        allow_cascade = bool(getattr(settings, "ENABLE_CROSS_PROVIDER_CASCADE", False)) and primary_prov not in (
            "local", "ollama", "lmstudio", "llamacpp"
        )
        if allow_cascade:
            if primary_prov == "groq":
                if (settings.ANTHROPIC_API_KEY or settings.CLAUDE_API_KEY) and "anthropic" not in cascade_chain:
                    cascade_chain.append("anthropic")
                if settings.TOGETHER_API_KEY and "together" not in cascade_chain:
                    cascade_chain.append("together")
                if settings.NVIDIA_API_KEY and "nvidia" not in cascade_chain:
                    cascade_chain.append("nvidia")
                if settings.OPENROUTER_API_KEY and "openrouter" not in cascade_chain:
                    cascade_chain.append("openrouter")
            elif primary_prov in ("nvidia", "nvidiaapi", "nim"):
                if (settings.ANTHROPIC_API_KEY or settings.CLAUDE_API_KEY) and "anthropic" not in cascade_chain:
                    cascade_chain.append("anthropic")
                if settings.OPENROUTER_API_KEY and "openrouter" not in cascade_chain:
                    cascade_chain.append("openrouter")
                if settings.TOGETHER_API_KEY and "together" not in cascade_chain:
                    cascade_chain.append("together")
            elif primary_prov == "together":
                if (settings.ANTHROPIC_API_KEY or settings.CLAUDE_API_KEY) and "anthropic" not in cascade_chain:
                    cascade_chain.append("anthropic")
                if settings.NVIDIA_API_KEY and "nvidia" not in cascade_chain:
                    cascade_chain.append("nvidia")
                if settings.OPENROUTER_API_KEY and "openrouter" not in cascade_chain:
                    cascade_chain.append("openrouter")
            elif primary_prov in ("anthropic", "claude"):
                if settings.OPENROUTER_API_KEY and "openrouter" not in cascade_chain:
                    cascade_chain.append("openrouter")
                if settings.NVIDIA_API_KEY and "nvidia" not in cascade_chain:
                    cascade_chain.append("nvidia")
                if settings.GROQ_API_KEY and "groq" not in cascade_chain:
                    cascade_chain.append("groq")

        last_error: Optional[Exception] = None

        for current_prov in cascade_chain:
            if current_prov != primary_prov:
                cooldown_until = _FALLBACK_PROVIDER_COOLDOWN.get(current_prov, 0.0)
                if cooldown_until > time.time():
                    continue

            # Resolve credentials for current provider in cascade
            if current_prov == self.provider:
                curr_api_key = self.api_key
                curr_base_url = self.base_url
                curr_headers = self.extra_headers
                curr_model = model
            elif current_prov in ("anthropic", "claude"):
                curr_api_key = settings.ANTHROPIC_API_KEY or settings.CLAUDE_API_KEY
                curr_base_url = "https://api.anthropic.com/v1"
                curr_headers = {
                    "anthropic-version": "2023-06-01",
                    "x-api-key": curr_api_key or ""
                }
                curr_model = ANTHROPIC_DEFAULT_FAST
            elif current_prov in ("nvidia", "nvidiaapi", "nim"):
                curr_api_key = settings.NVIDIA_API_KEY
                curr_base_url = settings.NVIDIA_BASE_URL or "https://integrate.api.nvidia.com/v1"
                curr_headers = {}
                curr_model = settings.NVIDIA_MODEL or settings.NVIDIA_MODEL_REASONING or "meta/llama-3.2-11b-vision-instruct"
            elif current_prov == "together":
                curr_api_key = settings.TOGETHER_API_KEY
                curr_base_url = settings.TOGETHER_BASE_URL or "https://api.together.xyz/v1"
                curr_headers = {}
                curr_model = "meta-llama/Llama-3.3-70B-Instruct-Turbo" if "reason" in model.lower() or "120b" in model.lower() else "meta-llama/Meta-Llama-3.1-8B-Instruct-Turbo"
            elif current_prov == "openrouter":
                curr_api_key = settings.OPENROUTER_API_KEY
                # LLM_BASE_URL belongs to the primary provider; OpenRouter always uses its own host.
                curr_base_url = "https://openrouter.ai/api/v1"
                curr_headers = {
                    "HTTP-Referer": settings.OPENROUTER_SITE_URL or "https://dristik.ai",
                    "X-Title": settings.OPENROUTER_SITE_NAME or "Dristik AI"
                }
                curr_model = (
                    getattr(settings, "LLM_MODEL_REASONING", None)
                    or getattr(settings, "LLM_MODEL", None)
                    or "deepseek/deepseek-chat"
                )
            elif current_prov == "groq":
                curr_api_key = settings.GROQ_API_KEY
                curr_base_url = getattr(settings, "GROQ_BASE_URL", None) or "https://api.groq.com/openai/v1"
                curr_headers = {}
                curr_model = settings.GROQ_MODEL_FAST or "openai/gpt-oss-20b"
            elif current_prov in ("local", "ollama", "lmstudio", "llamacpp"):
                curr_api_key = settings.LOCAL_LLM_API_KEY or "local"
                curr_base_url = (settings.LOCAL_LLM_BASE_URL or "http://127.0.0.1:11434/v1").rstrip("/")
                curr_headers = {}
                curr_model = model or settings.LOCAL_LLM_MODEL or "qwen2.5:1.5b-instruct"
            else:
                curr_api_key = self.api_key
                curr_base_url = self.base_url
                curr_headers = self.extra_headers
                curr_model = model

            # The provider this call explicitly asked for (provider_override) must run the model the
            # router selected for it. The per-provider defaults above are only for cascade fallbacks;
            # using them here silently swapped e.g. Sonnet 5.5 for deepseek/deepseek-chat.
            if current_prov == primary_prov and current_prov != self.provider and model:
                curr_model = model

            if not curr_api_key or not curr_api_key.strip():
                continue

            limiter = _GLOBAL_RATE_LIMITERS.get(current_prov)
            call_timeout = timeout or self.timeout

            # Groq-only token clamp to respect 8,000 TPM limit on free/on-demand tier
            effective_max_tokens = max_tokens
            if current_prov == "groq":
                est_prompt = int((len(system_prompt) + len(user_prompt)) / 3.8)
                if est_prompt + max_tokens > 7500:
                    effective_max_tokens = max(350, 7500 - est_prompt)
                    logger.info(
                        "[LLMClient][groq] Clamping max_tokens from %d to %d (prompt est: %d) to stay within 8,000 TPM limit",
                        max_tokens, effective_max_tokens, est_prompt
                    )

            # Max retries per provider with exponential backoff & randomized jitter (2s up to 30s)
            max_retries = max(settings.LLM_MAX_RETRIES, 3)
            # Rate limits get more patience than real errors: with the adaptive limiter the waits
            # are shared across callers, so extra attempts no longer flood the provider.
            rate_limit_retries = max(max_retries, getattr(settings, "LLM_RATE_LIMIT_RETRIES", 6))
            sem = get_provider_semaphore(current_prov)
            error_attempts = 0

            for attempt in range(rate_limit_retries):
                try:
                    # 1. Enforce token-bucket TPM/RPM rate limits before dispatching
                    if limiter:
                        estimated_tokens = len(system_prompt.split()) + len(user_prompt.split()) + int(effective_max_tokens * 0.5)
                        await limiter.acquire(estimated_tokens=estimated_tokens)

                    # 2. Bounded Concurrency Semaphore: at most LLM_MAX_CONCURRENCY in flight
                    async with sem:
                        if current_prov in ["anthropic", "claude"]:
                            anthropic_model = Settings._coerce_anthropic_model(curr_model, ANTHROPIC_DEFAULT_FAST)
                            anthropic_system = system_prompt
                            wants_json = response_format == "DEFAULT" or (
                                isinstance(response_format, dict) and response_format.get("type") == "json_object"
                            )
                            if wants_json:
                                anthropic_system = (
                                    f"{system_prompt or ''}\n\n"
                                    "Respond with a single valid JSON object only. "
                                    "No markdown fences, no preamble, no trailing commentary."
                                    ).strip()
                            anthropic_res = await self._generate_anthropic(
                                model=anthropic_model,
                                system_prompt=anthropic_system,
                                user_prompt=user_prompt,
                                temperature=temperature,
                                max_tokens=max_tokens,
                                timeout=call_timeout,
                                api_key=curr_api_key,
                                user_shared_prefix=user_shared_prefix,
                                json_schema=json_schema,
                                thinking_effort=thinking_effort,
                                user_cache_points=user_cache_points,
                            )
                            if cache_key and anthropic_res:
                                _put_cached_response(cache_key, anthropic_res)
                            return anthropic_res

                        completion_res = await self._single_chat_completion(
                            provider=current_prov,
                            base_url=curr_base_url,
                            api_key=curr_api_key,
                            extra_headers=curr_headers,
                            model=curr_model,
                            system_prompt=system_prompt,
                            user_prompt=user_prompt,
                            temperature=temperature,
                            max_tokens=effective_max_tokens,
                            response_format=response_format,
                            timeout=call_timeout,
                            user_shared_prefix=user_shared_prefix,
                            json_schema=json_schema,
                            thinking_effort=thinking_effort,
                            user_cache_points=user_cache_points,
                        )
                        if cache_key and completion_res:
                            _put_cached_response(cache_key, completion_res)
                        if limiter:
                            limiter.reward()
                        return completion_res

                except RateLimitException as rle:
                    last_error = rle
                    if limiter:
                        limiter.penalize(rle.retry_after_seconds)
                    base_delay = 2.0 * (2 ** attempt)
                    jitter = random.uniform(0.5, 2.0)
                    delay = min(60.0, max(2.0, max(rle.retry_after_seconds, base_delay) + jitter))
                    logger.warning(
                        "[LLMClient][%s] Rate limit (429/503/529) on attempt %d/%d. Backing off for %.2fs...",
                        current_prov, attempt + 1, rate_limit_retries, delay
                    )
                    if attempt < rate_limit_retries - 1:
                        await asyncio.sleep(delay)
                    else:
                        logger.warning("[LLMClient][%s] Exhausted %d retries on rate limits. Cascading.", current_prov, rate_limit_retries)
                except NonRetryableLLMError as nre:
                    last_error = nre
                    if current_prov != primary_prov and nre.status_code in (401, 403):
                        _FALLBACK_PROVIDER_COOLDOWN[current_prov] = time.time() + _FALLBACK_AUTH_COOLDOWN_SECONDS
                    logger.error(
                        "[LLMClient][%s] Non-retryable error (status=%s): %s. Cascading to next provider.",
                        current_prov, nre.status_code, nre
                    )
                    break
                except Exception as e:
                    last_error = e
                    msg = str(e).lower()
                    if "404" in msg or "does not exist" in msg or "not found" in msg or "unauthorized" in msg or "invalid_api_key" in msg:
                        logger.error("[LLMClient][%s] Non-recoverable error detected: %s. Aborting provider.", current_prov, e)
                        break
                    error_attempts += 1
                    base_delay = 2.0 * error_attempts
                    jitter = random.uniform(0.2, 1.0)
                    delay = min(30.0, base_delay + jitter)
                    logger.warning(
                        "[LLMClient][%s] Attempt %d/%d failed: %s (%s). Retrying in %.2fs...",
                        current_prov, error_attempts, max_retries, e, type(e).__name__, delay
                    )
                    if error_attempts >= max_retries:
                        break
                    await asyncio.sleep(delay)

        # If cascade exhausted, preserve specific exceptions for callers
        if isinstance(last_error, RateLimitException):
            raise last_error
        if isinstance(last_error, NonRetryableLLMError):
            raise last_error
        raise RuntimeError(f"All LLM providers in cascade failed. Last error: {last_error}")
