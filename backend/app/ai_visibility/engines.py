"""Monitored AI engines and how each one is actually observed.

Engines do not expose the same things. Some are consumer products observed through a collection
partner (Bright Data scrapes the real ChatGPT / Perplexity / Gemini / Google AI Mode UI, with
country targeting); Google AI Overviews is observed on a live Google results page (DataForSEO
SERP); the rest are model APIs that can return an answer, sometimes with web search, but never
reproduce the consumer product's personalization or location. Each engine therefore lists its
collection methods in order of fidelity, and an observation records which one produced it.

An engine with no configured method is UNAVAILABLE, not invisible. Meta AI has no accessible API
or collection integration, so it is catalogued as UNSUPPORTED and never scheduled.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# Collection methods, most to least faithful to what a real user sees.
LIVE_PRODUCT = "LIVE_PRODUCT"          # the consumer product UI, via a collection partner
SERP_OBSERVATION = "SERP_OBSERVATION"  # a live Google results page
API_WITH_SEARCH = "API_WITH_SEARCH"    # model API with web search / grounding
API_MODEL_ONLY = "API_MODEL_ONLY"      # model API answering from its weights

# Geography handling of a method.
GEO_CITY = "city"        # the provider accepts a city / region / country target (location name)
GEO_COUNTRY = "country"  # the provider accepts a country target
GEO_NONE = "none"        # no geographic control at all

# Observation status.
SUCCESS = "SUCCESS"          # a valid response was observed (it may legitimately contain no answer)
FAILED = "FAILED"            # the engine was asked and the request failed
UNAVAILABLE = "UNAVAILABLE"  # no configured method, unsupported engine, or blocked by budget/credits
EMPTY = "EMPTY"              # the engine answered with nothing usable (not a valid observation)
VALID_STATUSES = (SUCCESS,)

# Geography status of an observation: requested vs actually verified are kept apart.
GEO_PROVIDER_CONFIRMED = "PROVIDER_CONFIRMED"  # provider echoed the requested country back
GEO_PROVIDER_TARGETED = "PROVIDER_TARGETED"    # requested country was sent; provider did not echo it
GEO_COUNTRY_ONLY = "COUNTRY_ONLY"              # a city was requested; only the country could be applied
GEO_PROMPT_HINT_ONLY = "PROMPT_HINT_ONLY"      # location was stated in the prompt text only
GEO_NOT_CONTROLLED = "NOT_CONTROLLED"          # method has no geographic control
GEO_MISMATCH = "MISMATCH"                      # provider reports a different country than requested
GEO_CITY_TARGETED = "CITY_TARGETED"            # city (or region) sent as a provider location parameter
GEO_REGION_TARGETED = "REGION_TARGETED"        # region sent as a provider location parameter
# A provider "confirms" a location only with a location field it derived itself (``observed_country``),
# never by echoing back the target we sent: a requested location or a proxy exit is not proof.

MAX_ATTEMPTS = 2
RETRY_BACKOFF_S = 2.0
CALL_TIMEOUT_S = 120.0
_TRANSIENT_CODES = {0, 408, 425, 429, 500, 502, 503, 504}


@dataclass(frozen=True)
class Method:
    adapter_id: str              # id understood by app.geo.adapters.registry.get_adapter
    label: str
    collection: str
    provider_key: str            # provider key for budgets and usage (app.connectors.gateway)
    geo: str = GEO_NONE
    kwargs: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Engine:
    key: str
    name: str
    vendor: str
    methods: Tuple[Method, ...]
    # Google AI Overviews: a results page without an overview is a real observation (no visibility),
    # not a failure. For chat engines an empty answer is unusable.
    empty_is_observation: bool = False
    supported: bool = True
    note: str = ""

    def public(self) -> Dict[str, Any]:
        return {"key": self.key, "name": self.name, "vendor": self.vendor, "supported": self.supported,
                "note": self.note, "methods": [{"adapter_id": m.adapter_id, "label": m.label,
                                                "collection": m.collection, "geo": m.geo} for m in self.methods]}


_BD = "brightdata"
ENGINES: Dict[str, Engine] = {e.key: e for e in (
    Engine("chatgpt", "ChatGPT", "OpenAI", (
        Method("openai", "OpenAI API (no web search)", API_MODEL_ONLY, "openai", kwargs={"enable_search": False}),
        Method("dataforseo_chatgpt", "ChatGPT via DataForSEO LLM Responses", API_MODEL_ONLY, "dataforseo"),
    ), note="The model's own knowledge: what ChatGPT says without browsing."),
    Engine("chatgpt_search", "ChatGPT Search", "OpenAI", (
        Method("chatgpt_consumer", "ChatGPT consumer UI via Bright Data", LIVE_PRODUCT, _BD, GEO_COUNTRY),
        Method("openai", "OpenAI API with web search", API_WITH_SEARCH, "openai", kwargs={"enable_search": True}),
    ), note="Browsing answers with sources."),
    Engine("google_ai_overviews", "Google AI Overviews", "Google", (
        Method("google_ai_overview", "Live Google results page via DataForSEO", SERP_OBSERVATION, "dataforseo",
               GEO_CITY),
    ), empty_is_observation=True, note="A results page without an AI Overview counts as an observation with no visibility."),
    Engine("google_ai_mode", "Google AI Mode", "Google", (
        Method("google_ai_mode", "Google AI Mode UI via Bright Data", LIVE_PRODUCT, _BD, GEO_COUNTRY),
    )),
    Engine("gemini", "Gemini", "Google", (
        Method("gemini_consumer", "Gemini consumer UI via Bright Data", LIVE_PRODUCT, _BD, GEO_COUNTRY),
        Method("gemini", "Gemini API with Google Search grounding", API_WITH_SEARCH, "gemini",
               kwargs={"enable_search": True}),
        Method("dataforseo_gemini", "Gemini via DataForSEO LLM Responses", API_MODEL_ONLY, "dataforseo"),
    )),
    Engine("perplexity", "Perplexity", "Perplexity", (
        Method("perplexity_consumer", "Perplexity consumer UI via Bright Data", LIVE_PRODUCT, _BD, GEO_COUNTRY),
        Method("perplexity", "Perplexity Sonar API", API_WITH_SEARCH, "perplexity"),
        Method("dataforseo_perplexity", "Perplexity via DataForSEO LLM Responses", API_WITH_SEARCH, "dataforseo"),
    )),
    Engine("claude", "Claude", "Anthropic", (
        Method("claude", "Anthropic API with web search", API_WITH_SEARCH, "anthropic", kwargs={"enable_search": True}),
        Method("dataforseo_claude", "Claude via DataForSEO LLM Responses", API_MODEL_ONLY, "dataforseo"),
    )),
    Engine("copilot", "Microsoft Copilot", "Microsoft", (
        Method("copilot", "Copilot endpoint (COPILOT_ENDPOINT_URL)", API_WITH_SEARCH, "copilot"),
    )),
    Engine("grok", "Grok", "xAI", (
        Method("grok", "xAI API", API_MODEL_ONLY, "xai"),
    )),
    Engine("deepseek", "DeepSeek", "DeepSeek", (
        Method("deepseek", "DeepSeek API", API_MODEL_ONLY, "deepseek"),
    )),
    Engine("mistral", "Mistral", "Mistral AI", (
        Method("mistral", "Mistral API", API_MODEL_ONLY, "mistral"),
    ), note="Parametric knowledge from Mistral API."),
    Engine("qwen", "Qwen", "Alibaba Cloud", (
        Method("qwen", "Qwen API (DashScope / OpenRouter)", API_MODEL_ONLY, "qwen"),
    ), note="Parametric knowledge from Qwen API."),
    Engine("meta_ai", "Meta AI", "Meta", (), supported=False,
           note="Meta AI has no public API or collection integration; it cannot be monitored."),
)}


def engine(key: str) -> Engine:
    if key not in ENGINES:
        raise ValueError(f"Unknown engine '{key}'.")
    return ENGINES[key]


def _default_factory(adapter_id: str):
    from app.geo.adapters.registry import get_adapter

    return get_adapter(adapter_id)


# Tests replace this to inject fake adapters.
adapter_factory: Callable[[str], Any] = _default_factory


def resolve(key: str) -> Tuple[Optional[Method], Any, List[str]]:
    """First configured method for an engine: (method, adapter, reasons other methods were skipped)."""
    eng = engine(key)
    if not eng.supported:
        return None, None, [eng.note]
    reasons: List[str] = []
    for m in eng.methods:
        try:
            adapter = adapter_factory(m.adapter_id)
        except Exception as exc:  # a broken adapter must not hide the next method
            reasons.append(f"{m.label}: {type(exc).__name__}")
            continue
        if adapter is not None and adapter.is_configured():
            return m, adapter, reasons
        reasons.append(f"{m.label}: not configured")
    return None, None, reasons


def availability() -> List[Dict[str, Any]]:
    """Every catalogued engine with the method that would be used right now, or why none can."""
    out = []
    for key, eng in ENGINES.items():
        method, adapter, reasons = resolve(key)
        out.append({**eng.public(), "available": method is not None,
                    "active_method": None if method is None else {
                        "adapter_id": method.adapter_id, "label": method.label, "collection": method.collection,
                        "geo": method.geo, "model": getattr(adapter, "model", "") or ""},
                    "unavailable_reasons": [] if method else reasons})
    return out


def _accepted_kwargs(fn: Callable, candidates: Dict[str, Any]) -> Dict[str, Any]:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return {}
    if any(p.kind == p.VAR_KEYWORD for p in params.values()):
        return dict(candidates)
    return {k: v for k, v in candidates.items() if k in params}


def _declares(fn: Callable, name: str) -> bool:
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def localized_prompt(prompt: str, location: Dict[str, Any]) -> str:
    from app.ai_visibility.store import location_label

    return f"{prompt}\n\n(Answer for someone located in {location_label(location)}.)"


def _is_transient(status_code: int, error: str) -> bool:
    low = (error or "").lower()
    return status_code in _TRANSIENT_CODES or "timeout" in low or "rate limit" in low or "temporar" in low


GEO_LEVEL_RANK = {"country": 1, "region": 2, "city": 3}


def geo_capability(method: Method) -> Dict[str, Any]:
    """What a collection method can do geographically, and how."""
    if method.geo == GEO_CITY:
        return {"levels": ["country", "region", "city"], "mechanism": "provider_location_parameter",
                "detail": "The provider accepts a location name (city, region or country) for the request."}
    if method.geo == GEO_COUNTRY:
        return {"levels": ["country"], "mechanism": "provider_country_parameter",
                "detail": "The provider routes the request through the requested country (its own regional "
                          "infrastructure). Cities and regions cannot be targeted."}
    return {"levels": [], "mechanism": "none",
            "detail": "No geographic control. A location can only be stated in the prompt text (if enabled)."}


def apply_location(method: Method, location: Dict[str, Any], localize: bool) -> Dict[str, Any]:
    """Route a location to the most precise mechanism the method supports.

    Returns provider kwargs plus the ``applied`` record: the level actually targeted and how."""
    from app.ai_visibility import geo_registry
    from app.workspace.markets import COUNTRIES, location_code

    place = geo_registry.resolve(location)
    requested = place["level"]
    country = (location.get("country") or "US").upper()
    kwargs: Dict[str, Any] = {}
    applied = {"requested_level": requested, "level": "none", "mechanism": "none", "provider_value": None,
               "hinted_in_prompt": False}
    if method.geo in (GEO_CITY, GEO_COUNTRY):
        kwargs.update(country=country, language_code=(location.get("language") or "en").lower())
        if country in COUNTRIES:
            kwargs["location_code"] = location_code(country)
        applied.update(level="country", mechanism="provider_country_parameter", provider_value=country)
        if method.geo == GEO_CITY and requested in ("city", "region") and place.get("provider_name"):
            kwargs["location_name"] = place["provider_name"]
            kwargs.pop("location_code", None)
            applied.update(level=requested, mechanism="provider_location_parameter", provider_value=place["provider_name"])
    if applied["level"] == "none" and localize and (location.get("country") or location.get("city") or location.get("region")):
        applied.update(level="prompt", mechanism="prompt_hint", hinted_in_prompt=True)
    elif localize and requested in ("city", "region") and GEO_LEVEL_RANK.get(applied["level"], 0) < GEO_LEVEL_RANK[requested]:
        # Country targeted at the provider; the finer place can only be stated in the prompt.
        applied["hinted_in_prompt"] = True
    applied["registered_place"] = place["registered"]
    return {"kwargs": kwargs, "applied": applied, "place": place}


def _geo_outcome(method: Method, location: Dict[str, Any], applied: Dict[str, Any], meta: Dict[str, Any]) -> Tuple[str, Optional[Dict[str, Any]]]:
    if method.geo == GEO_NONE or applied["level"] in ("none", "prompt"):
        return (GEO_PROMPT_HINT_ONLY if applied.get("hinted_in_prompt") else GEO_NOT_CONTROLLED), None
    requested = (location.get("country") or "").upper()
    observed = str(meta.get("observed_country") or "").upper()
    if observed:
        verified = {"country": observed, "source": str(meta.get("observed_country_source") or "provider_response")}
        if observed != requested:
            return GEO_MISMATCH, verified
        if applied["requested_level"] in ("city", "region") and applied["level"] == "country":
            return GEO_COUNTRY_ONLY, verified
        return GEO_PROVIDER_CONFIRMED, verified
    if applied["level"] == "city":
        return GEO_CITY_TARGETED, None
    if applied["level"] == "region":
        return GEO_REGION_TARGETED, None
    if applied["requested_level"] in ("city", "region"):
        return GEO_COUNTRY_ONLY, None
    return GEO_PROVIDER_TARGETED, None


async def execute(org_id: str, engine_key: str, prompt: str, location: Dict[str, Any], *,
                  localize_api_prompts: bool = False, history: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Ask one engine one prompt in one location. Never raises; always returns an observation body.

    ``history`` (earlier turns of a conversation) is sent only to adapters that accept it; the result's
    ``conversation_mode`` says whether the engine saw the earlier turns (CONTEXTUAL) or answered the
    turn on its own (INDEPENDENT)."""
    from app.connectors import gateway

    eng = engine(engine_key)
    base: Dict[str, Any] = {"engine_key": engine_key, "method_id": None, "collection": None, "model_version": "",
                            "raw_content": "", "citations": [], "sources": [], "latency_ms": None, "attempts": 0,
                            "error": None, "answer_present": False, "geo_status": GEO_NOT_CONTROLLED,
                            "verified_geo": None, "provider_metadata": {}}
    method, adapter, reasons = resolve(engine_key)
    if method is None:
        return {**base, "status": UNAVAILABLE, "error": "; ".join(reasons) or "No collection method configured."}

    routing = apply_location(method, location, localize_api_prompts)
    applied = routing["applied"]
    kwargs: Dict[str, Any] = {**dict(method.kwargs), **routing["kwargs"]}
    if "location_name" in kwargs and "location_name" not in _accepted_kwargs(adapter.execute_query, {"location_name": 1}):
        # The adapter cannot take a location name: fall back to the country.
        from app.workspace.markets import COUNTRIES, location_code

        kwargs.pop("location_name")
        if kwargs.get("country") in COUNTRIES:
            kwargs["location_code"] = location_code(kwargs["country"])
        applied.update(level="country", mechanism="provider_country_parameter", provider_value=kwargs.get("country"),
                       hinted_in_prompt=applied["hinted_in_prompt"] or localize_api_prompts)
    kwargs = _accepted_kwargs(adapter.execute_query, kwargs)
    kwargs.pop("history", None)
    if history and _declares(adapter.execute_query, "history"):  # **kwargs does not count: it would be ignored
        kwargs["history"] = history
    base["conversation_mode"] = ("CONTEXTUAL" if "history" in kwargs else "INDEPENDENT") if history else None
    if method.geo != GEO_NONE and not ({"country", "location_code", "location_name"} & set(kwargs)):
        applied.update(level="none", mechanism="none", provider_value=None)  # adapter ignores location entirely
    sent_prompt = localized_prompt(prompt, location) if applied["hinted_in_prompt"] else prompt
    base["geo_applied"] = applied
    base["sent_prompt"] = sent_prompt
    # The registry may route an id through another provider (e.g. DataForSEO when no OpenAI key is set);
    # record the adapter that actually answered.
    base.update(method_id=method.adapter_id, collection=method.collection,
                model_version=getattr(adapter, "model", "") or "",
                provider_metadata={"adapter_class": type(adapter).__name__})

    try:
        reservation = gateway.reserve(org_id, method.provider_key, f"ai_visibility/{engine_key}", gateway.BUILTIN)
    except (gateway.BudgetExceeded, gateway.InsufficientCredits, gateway.BuiltinNotAllowed) as exc:
        return {**base, "status": UNAVAILABLE, "error": f"Blocked before sending: {exc}", "blocked": True}

    resp, error, status_code = None, None, 0
    attempts = 0
    t0 = time.monotonic()
    while attempts < MAX_ATTEMPTS:
        attempts += 1
        try:
            resp = await asyncio.wait_for(adapter.execute_query(sent_prompt, **kwargs), timeout=CALL_TIMEOUT_S)
            status_code = int(getattr(resp, "status_code", 0) or 0)
            error = getattr(resp, "error", None)
            if getattr(resp, "is_live", False) and not error:
                break
            error = error or "Engine returned no live response."
        except Exception as exc:
            resp, status_code, error = None, 0, f"{type(exc).__name__}: {exc}"[:300]
        if attempts < MAX_ATTEMPTS and _is_transient(status_code, error or ""):
            await asyncio.sleep(RETRY_BACKOFF_S * attempts)
            continue
        break

    base["attempts"] = attempts
    if resp is None or not getattr(resp, "is_live", False) or error:
        gateway.release(reservation, (error or "failed")[:120])
        return {**base, "status": FAILED, "error": (error or "Request failed.")[:500],
                "latency_ms": round((time.monotonic() - t0) * 1000, 1)}

    gateway.settle(reservation, cost_usd=float(getattr(resp, "estimated_cost_usd", 0) or 0) or None,
                   cost_source="provider_reported" if getattr(resp, "estimated_cost_usd", 0) else None)
    meta = {**base["provider_metadata"], **dict(getattr(resp, "tool_use_metadata", None) or {})}
    text = (getattr(resp, "raw_content", "") or "").strip()
    geo_status, verified = _geo_outcome(method, location, applied, meta)
    present = bool(text) and meta.get("ai_overview_present", True) is not False
    status = SUCCESS if (present or eng.empty_is_observation) else EMPTY
    return {**base, "status": status, "raw_content": text,
            "citations": [str(u) for u in (getattr(resp, "citations", None) or []) if u],
            "sources": list(getattr(resp, "sources", None) or []),
            "model_version": getattr(resp, "model_version", "") or base["model_version"],
            "latency_ms": getattr(resp, "latency_ms", None), "answer_present": present,
            "geo_status": geo_status, "verified_geo": verified, "provider_metadata": meta, "geo_applied": applied,
            "error": None if status == SUCCESS else "Engine returned an empty answer."}
