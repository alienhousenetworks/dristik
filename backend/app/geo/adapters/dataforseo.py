"""
DataForSEO AI Optimization & Generative Engine Adapter (Phase 4).

Queries generative AI surfaces (ChatGPT, Perplexity, Gemini, Claude) via
DataForSEO's AI Optimization / LLM Responses Live API:
https://api.dataforseo.com/v3/ai_optimization/llm_responses/live

GOVERNANCE CONTRACT:
- Fails closed with zero fake data (HTTP 401 when unconfigured).
- Sets testing_mode to LIVE_PRODUCT_TEST or API_WITH_SEARCH.
- Extracts clean markdown content, direct web citations, latency, and token estimates.
- Strips CDN/tracking artifacts via filter_third_party_citations.
"""
from __future__ import annotations

import base64
import os
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

from app.core.config import settings
from app.geo.adapters.base import (
    BaseGeoEngineAdapter,
    EnginePromptRequest,
    EngineRawResponse,
)
from app.geo.adapters.brightdata import filter_third_party_citations
from app.geo.models import GEOTestingMode

DATAFORSEO_AI_ENDPOINTS: Dict[str, str] = {
    "chatgpt": "https://api.dataforseo.com/v3/ai_optimization/chat_gpt/llm_responses/live",
    "perplexity": "https://api.dataforseo.com/v3/ai_optimization/perplexity/llm_responses/live",
    "claude": "https://api.dataforseo.com/v3/ai_optimization/claude/llm_responses/live",
    "gemini": "https://api.dataforseo.com/v3/ai_optimization/gemini/llm_responses/live",
}
DATAFORSEO_AI_URL = DATAFORSEO_AI_ENDPOINTS["chatgpt"]
DEFAULT_TIMEOUT_SECONDS = 30.0

ENGINE_MAPPINGS: Dict[str, Dict[str, Any]] = {
    "dataforseo_ai": {
        "display_name": "DataForSEO AI Optimization",
        "default_engine": "chatgpt",
        "supported_engines": ["chatgpt", "perplexity", "gemini", "claude"],
    },
    "dataforseo_chatgpt": {
        "display_name": "ChatGPT (via DataForSEO AI)",
        "default_engine": "chatgpt",
        "supported_engines": ["chatgpt", "gpt-4o", "gpt-4o-mini"],
    },
    "dataforseo_perplexity": {
        "display_name": "Perplexity (via DataForSEO AI)",
        "default_engine": "perplexity",
        "supported_engines": ["perplexity", "sonar"],
    },
    "dataforseo_gemini": {
        "display_name": "Google Gemini (via DataForSEO AI)",
        "default_engine": "gemini",
        "supported_engines": ["gemini", "gemini-1.5-pro", "gemini-1.5-flash"],
    },
    "dataforseo_claude": {
        "display_name": "Claude (via DataForSEO AI)",
        "default_engine": "claude",
        "supported_engines": ["claude", "claude-3-5-sonnet"],
    },
}


class DataForSeoAiAdapter(BaseGeoEngineAdapter):
    """
    Adapter querying DataForSEO's AI Optimization API to observe generative
    engine answers, citations, and brand visibility across LLM platforms.
    """

    engine_id: str = "dataforseo_ai"
    display_name: str = "DataForSEO AI Optimization"
    default_model: str = "chatgpt"
    supported_models: List[str] = ["chatgpt", "perplexity", "gemini", "claude"]
    default_testing_mode: GEOTestingMode = GEOTestingMode.LIVE_PRODUCT_TEST
    supports_web_search: bool = True
    supports_citation_metadata: bool = True
    supports_tool_use_metadata: bool = True
    supports_geo_controls: bool = True
    rate_limit_rpm: Optional[int] = 120
    cost_per_1k_input_usd: float = 0.005
    cost_per_1k_output_usd: float = 0.015

    def __init__(
        self,
        login: Optional[str] = None,
        password: Optional[str] = None,
        model: Optional[str] = None,
        engine_id: Optional[str] = None,
        display_name: Optional[str] = None,
    ):
        resolved_login = (
            login
            or getattr(settings, "DATAFORSEO_LOGIN", None)
            or os.getenv("DATAFORSEO_LOGIN", "")
        )
        resolved_pwd = (
            password
            or getattr(settings, "DATAFORSEO_PASSWORD", None)
            or os.getenv("DATAFORSEO_PASSWORD", "")
        )
        super().__init__(api_key=resolved_login, model=model or self.default_model)
        self.login = resolved_login.strip() if resolved_login else ""
        self.password = resolved_pwd.strip() if resolved_pwd else ""

        if engine_id:
            self.engine_id = engine_id
        if display_name:
            self.display_name = display_name
        elif self.engine_id in ENGINE_MAPPINGS:
            self.display_name = ENGINE_MAPPINGS[self.engine_id]["display_name"]

    def is_configured(self) -> bool:
        return bool(self.login and self.password)

    async def execute_prompt(
        self,
        request: EnginePromptRequest | Dict[str, Any],
        client: Optional[httpx.AsyncClient] = None,
    ) -> EngineRawResponse:
        req = request if isinstance(request, EnginePromptRequest) else EnginePromptRequest(**request)
        return await self.execute_query(
            prompt=req.prompt,
            locale=req.locale,
            client=client,
            max_tokens=req.max_tokens,
        )

    async def execute_query(
        self,
        prompt: str,
        locale: str = "en-US",
        client: Optional[httpx.AsyncClient] = None,
        *,
        max_tokens: int = 500,
    ) -> EngineRawResponse:
        start_time = time.perf_counter()

        if not self.is_configured():
            return EngineRawResponse(
                engine_id=self.engine_id,
                engine_name=self.display_name,
                model_version=self.model,
                requested_model=self.model,
                raw_content="",
                status_code=401,
                error=(
                    "DataForSEO credentials not configured. Set DATAFORSEO_LOGIN and "
                    "DATAFORSEO_PASSWORD in .env to query AI Optimization."
                ),
                is_live=False,
                testing_mode=self.default_testing_mode,
            )

        auth_str = f"{self.login}:{self.password}"
        encoded_auth = base64.b64encode(auth_str.encode("utf-8")).decode("utf-8")
        headers = {
            "Authorization": f"Basic {encoded_auth}",
            "Content-Type": "application/json",
        }

        # Determine target model family (chatgpt, perplexity, gemini, claude)
        target_model = (self.model or "chatgpt").lower()
        if "perplexity" in target_model or "sonar" in target_model:
            platform_target = "perplexity"
        elif "gemini" in target_model:
            platform_target = "gemini"
        elif "claude" in target_model:
            platform_target = "claude"
        else:
            platform_target = "chatgpt"

        payload = [
            {
                "platform": platform_target,
                "model": self.model,
                "prompt": prompt,
                "location_code": 2840,  # US default
                "language_code": "en",
            }
        ]

        endpoint_url = DATAFORSEO_AI_ENDPOINTS.get(platform_target, DATAFORSEO_AI_URL)

        async def _dispatch(c: httpx.AsyncClient) -> EngineRawResponse:
            try:
                res = await c.post(
                    endpoint_url,
                    headers=headers,
                    json=payload,
                    timeout=DEFAULT_TIMEOUT_SECONDS,
                )
                latency = round((time.perf_counter() - start_time) * 1000, 1)

                if res.status_code == 200:
                    data = res.json()
                    tasks = data.get("tasks") or []
                    if not tasks:
                        return EngineRawResponse(
                            engine_id=self.engine_id,
                            engine_name=self.display_name,
                            model_version=self.model,
                            requested_model=self.model,
                            raw_content="",
                            status_code=502,
                            error="DataForSEO AI Optimization returned no task envelope.",
                            latency_ms=latency,
                            is_live=False,
                            testing_mode=self.default_testing_mode,
                        )

                    first_task = tasks[0]
                    task_status = first_task.get("status_code")
                    if task_status != 20000:
                        return EngineRawResponse(
                            engine_id=self.engine_id,
                            engine_name=self.display_name,
                            model_version=self.model,
                            requested_model=self.model,
                            raw_content="",
                            status_code=400,
                            error=first_task.get("status_message") or f"Task error status {task_status}",
                            latency_ms=latency,
                            is_live=False,
                            testing_mode=self.default_testing_mode,
                        )

                    results = first_task.get("result") or []
                    first_res = results[0] if results and isinstance(results[0], dict) else {}
                    items = first_res.get("items") or []

                    raw_text = ""
                    raw_citations: List[str] = []
                    sources_meta: List[Dict[str, Any]] = []

                    # Extract generated response and citation items
                    if "text" in first_res and first_res["text"]:
                        raw_text = str(first_res["text"])
                    elif "response" in first_res and first_res["response"]:
                        raw_text = str(first_res["response"])

                    for item in items:
                        if isinstance(item, dict):
                            i_type = item.get("type")
                            if i_type in ("llm_response", "text_response") and not raw_text:
                                raw_text = item.get("text") or item.get("description") or ""
                            elif i_type in ("citation", "source", "link"):
                                url = item.get("url") or item.get("link")
                                if url:
                                    raw_citations.append(str(url))
                                    sources_meta.append({
                                        "url": str(url),
                                        "title": item.get("title") or "",
                                        "snippet": item.get("snippet") or "",
                                    })

                    # If no items explicitly typed citations, extract from urls in result
                    if not raw_citations:
                        for u in first_res.get("citations") or first_res.get("sources") or []:
                            if isinstance(u, str):
                                raw_citations.append(u)
                            elif isinstance(u, dict) and u.get("url"):
                                raw_citations.append(str(u["url"]))

                    clean_citations = filter_third_party_citations(raw_citations)

                    return EngineRawResponse(
                        engine_id=self.engine_id,
                        engine_name=self.display_name,
                        model_version=self.model,
                        requested_model=self.model,
                        raw_content=raw_text,
                        citations=clean_citations,
                        sources=sources_meta,
                        status_code=200,
                        latency_ms=latency,
                        is_live=True,
                        testing_mode=self.default_testing_mode,
                        prompt_tokens=len(prompt.split()),
                        completion_tokens=len(raw_text.split()),
                        tool_use_metadata={
                            "task_id": first_task.get("id"),
                            "cost": first_task.get("cost", 0.0),
                            "platform": platform_target,
                        },
                    )
                else:
                    return EngineRawResponse(
                        engine_id=self.engine_id,
                        engine_name=self.display_name,
                        model_version=self.model,
                        requested_model=self.model,
                        raw_content="",
                        status_code=res.status_code,
                        error=f"DataForSEO AI Optimization HTTP {res.status_code}: {res.text[:200]}",
                        latency_ms=latency,
                        is_live=False,
                        testing_mode=self.default_testing_mode,
                    )
            except Exception as exc:
                latency = round((time.perf_counter() - start_time) * 1000, 1)
                return EngineRawResponse(
                    engine_id=self.engine_id,
                    engine_name=self.display_name,
                    model_version=self.model,
                    requested_model=self.model,
                    raw_content="",
                    status_code=500,
                    error=f"DataForSEO AI request failed: {str(exc)}",
                    latency_ms=latency,
                    is_live=False,
                    testing_mode=self.default_testing_mode,
                )

        if client is not None:
            return await _dispatch(client)
        async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_SECONDS) as new_client:
            return await _dispatch(new_client)
