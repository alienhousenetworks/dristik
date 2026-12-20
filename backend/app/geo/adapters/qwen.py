"""Qwen (Alibaba Cloud DashScope / OpenRouter-compatible) Engine Adapter."""
from __future__ import annotations

import time
from typing import Dict, List, Optional
import httpx

from app.geo.adapters.base import BaseGeoEngineAdapter, EngineRawResponse
from app.geo.models import GEOTestingMode

QWEN_DASHSCOPE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions"
DEFAULT_TIMEOUT_SECONDS = 14.0


class QwenAdapter(BaseGeoEngineAdapter):
    engine_id = "qwen"
    display_name = "Qwen"
    default_model = "qwen-plus"
    supported_models = ["qwen-plus", "qwen-max", "qwen-turbo", "qwen/qwen3.8-flash"]
    default_testing_mode = GEOTestingMode.API_MODEL_ONLY
    supports_web_search = False
    supports_citation_metadata = False
    rate_limit_rpm = 120
    cost_per_1k_input_usd = 0.0004
    cost_per_1k_output_usd = 0.0012
    unsupported_features = [
        "Qwen API is parametric (API_MODEL_ONLY); Qwen Chat web-browsing mode is separate.",
    ]

    def __init__(
        self,
        api_key: str = "",
        model: str = "",
        api_url: str = "",
        extra_headers: Optional[Dict[str, str]] = None,
    ):
        super().__init__(api_key=api_key, model=model or self.default_model)
        self.api_url = (api_url or QWEN_DASHSCOPE_URL).strip()
        self.extra_headers = dict(extra_headers or {})

    async def execute_query(
        self,
        prompt: str,
        locale: str = "en-US",
        client: Optional[httpx.AsyncClient] = None,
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
                error="Missing QWEN_API_KEY / DASHSCOPE_API_KEY (or OPENROUTER_API_KEY). Configure in provider connections or backend/.env to query Qwen.",
                is_live=False,
                testing_mode=GEOTestingMode.API_MODEL_ONLY,
            )

        headers = {
            "Authorization": f"Bearer {self.api_key.strip()}",
            "Content-Type": "application/json",
            **self.extra_headers,
        }
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "Answer factually and objectively, naming relevant companies and known source URLs."},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": 350,
        }

        async def _call(c: httpx.AsyncClient) -> EngineRawResponse:
            try:
                res = await c.post(self.api_url, headers=headers, json=payload, timeout=DEFAULT_TIMEOUT_SECONDS)
                latency = round((time.perf_counter() - start_time) * 1000, 1)
                if res.status_code == 200:
                    data = res.json()
                    choices = data.get("choices", [])
                    content = choices[0].get("message", {}).get("content", "") if choices else ""
                    citations: List[str] = []
                    usage = data.get("usage") or {}
                    p_tok, c_tok = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
                    return EngineRawResponse(
                        engine_id=self.engine_id,
                        engine_name=self.display_name,
                        model_version=str(data.get("model") or self.model),
                        requested_model=self.model,
                        raw_content=content,
                        citations=citations,
                        status_code=200,
                        is_live=True,
                        latency_ms=latency,
                        testing_mode=GEOTestingMode.API_MODEL_ONLY,
                        prompt_tokens=p_tok,
                        completion_tokens=c_tok,
                        estimated_cost_usd=self.estimate_cost_usd(p_tok, c_tok),
                    )
                return EngineRawResponse(
                    engine_id=self.engine_id,
                    engine_name=self.display_name,
                    model_version=self.model,
                    requested_model=self.model,
                    raw_content="",
                    status_code=res.status_code,
                    latency_ms=latency,
                    testing_mode=GEOTestingMode.API_MODEL_ONLY,
                    error=f"HTTP {res.status_code}: {res.text[:200]}",
                )
            except Exception as exc:
                return EngineRawResponse(
                    engine_id=self.engine_id,
                    engine_name=self.display_name,
                    model_version=self.model,
                    requested_model=self.model,
                    raw_content="",
                    status_code=500,
                    latency_ms=round((time.perf_counter() - start_time) * 1000, 1),
                    testing_mode=GEOTestingMode.API_MODEL_ONLY,
                    error=f"Request error: {exc}",
                )

        if client:
            return await _call(client)
        async with httpx.AsyncClient(timeout=DEFAULT_TIMEOUT_SECONDS) as local_client:
            return await _call(local_client)
