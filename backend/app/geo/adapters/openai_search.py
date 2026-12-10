"""ChatGPT / OpenAI Engine Adapter.

Honestly distinguishes `API_MODEL_ONLY` chat completions from `API_WITH_SEARCH`
search-grounded models, records exact provider-reported model version and token
usage, and refuses silent model fallbacks unless explicitly opted in.
"""
from __future__ import annotations

import os
import re
import time
from typing import Any, Dict, List, Optional
import httpx

from app.geo.adapters.base import BaseGeoEngineAdapter, EnginePromptRequest, EngineRawResponse, history_messages
from app.geo.models import GEOTestingMode

OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"
DEFAULT_TIMEOUT_SECONDS = 14.0
# Live web search adds 5-30s per call.
SEARCH_TIMEOUT_SECONDS = float(os.environ.get("AI_CITATION_SEARCH_TIMEOUT") or 45.0)


# Per-call search fee by route (USD). OpenAI web search preview on non-reasoning models is
# $25/1k calls; the Responses web_search tool is $10/1k; OpenRouter Exa is $7/1k requests.
_SEARCH_FEE_USD = {
    "openai_search_preview": 0.025,
    "openai_responses_web_search": 0.01,
    "exa": 0.007,
    "web_plugin": 0.01,
    "web_plugin_fallback": 0.017,  # failed Exa attempt + web plugin
    "native": 0.005,
}


def _parse_flag(val: Any, default: bool) -> bool:
    if val is None or str(val).strip() == "":
        return default
    return str(val).strip().lower() in ("1", "true", "yes", "on", "t")


class OpenAISearchAdapter(BaseGeoEngineAdapter):
    engine_id = "chatgpt"
    display_name = "ChatGPT (OpenAI)"
    default_model = "openai/gpt-oss-20b"
    supported_models = ["gpt-4o-mini", "gpt-4o", "gpt-4o-search-preview", "openai/gpt-oss-20b"]
    default_testing_mode = GEOTestingMode.API_WITH_SEARCH
    supports_web_search = True  # OpenRouter web plugin / Sonar, OpenAI search-preview or Responses web_search
    supports_citation_metadata = True
    supports_tool_use_metadata = True
    supports_geo_controls = False
    rate_limit_rpm = 500
    cost_per_1k_input_usd = 0.00015
    cost_per_1k_output_usd = 0.00060
    cost_per_search_use_usd = 0.01  # OpenAI web_search $10/1k; OpenRouter Exa $7/1k requests
    unsupported_features = [
        "Consumer ChatGPT memory/personalization is not replicated via API.",
        "Together / NVIDIA gateways have no live search; their answers are API_MODEL_ONLY and are not counted as citations.",
    ]

    def __init__(
        self,
        api_key: str = "",
        model: str = "",
        base_url: str = "",
        extra_headers: Optional[Dict[str, str]] = None,
        engine_id: str = "",
        display_name: str = "",
    ):
        super().__init__(api_key=api_key, model=model)
        self.base_url = (base_url or OPENAI_API_URL).rstrip("/")
        self.extra_headers = extra_headers or {}
        if engine_id:
            self.engine_id = engine_id
        if display_name:
            self.display_name = display_name

    def _detect_testing_mode(self, model_name: str, enable_search: bool) -> GEOTestingMode:
        low = (model_name or "").lower()
        if enable_search or "search" in low or ":online" in low or "perplexity/" in low:
            return GEOTestingMode.API_WITH_SEARCH
        return GEOTestingMode.API_MODEL_ONLY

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
            allow_fallback=req.allow_fallback,
            enable_search=req.enable_search,
            max_tokens=req.max_tokens,
        )

    # ------------------------------------------------------------------ search routing
    def _search_plan(self, enable_search: bool) -> Dict[str, Any]:
        """
        Decide how this call is search-grounded. Through OpenRouter every model gets a live
        web search (Exa first, web plugin fallback; Sonar / :online search natively). Direct
        OpenAI uses search-preview chat models or the Responses API web_search tool. Other
        gateways (Together, NVIDIA) have no search: their answers are returned as API_MODEL_ONLY
        and the benchmark runner does not count them as citation measurements.
        """
        low_model = (self.model or "").lower()
        if "openrouter" in self.base_url:
            if low_model.startswith("perplexity/") or ":online" in low_model:
                return {"kind": "openrouter_native"}
            if not _parse_flag(os.environ.get("AI_CITATION_WEB_SEARCH"), True):
                return {"kind": "none", "reason": "AI_CITATION_WEB_SEARCH=false"}
            mode = (os.environ.get("AI_CITATION_OPENROUTER_SEARCH_MODE") or "auto").strip().lower()
            return {"kind": "openrouter_plugin", "mode": mode if mode in ("auto", "exa", "web") else "auto"}
        if "api.openai.com" in self.base_url:
            if "search" in low_model:
                return {"kind": "openai_search_preview"}
            return {"kind": "openai_responses"}
        return {"kind": "none", "reason": "This gateway has no verified live-search adapter."}

    async def execute_query(
        self,
        prompt: str,
        locale: str = "en-US",
        client: Optional[httpx.AsyncClient] = None,
        *,
        allow_fallback: bool = False,
        enable_search: bool = True,
        max_tokens: int = 350,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> EngineRawResponse:
        # allow_fallback is accepted for API compatibility but never swaps models: a result
        # must be attributed to the model that produced it.
        start_time = time.perf_counter()
        plan = self._search_plan(enable_search)
        searching = plan["kind"] != "none"
        testing_mode = GEOTestingMode.API_WITH_SEARCH if searching else GEOTestingMode.API_MODEL_ONLY
        timeout = SEARCH_TIMEOUT_SECONDS if searching else DEFAULT_TIMEOUT_SECONDS

        def _error(status: int, msg: str) -> EngineRawResponse:
            return EngineRawResponse(
                engine_id=self.engine_id,
                engine_name=self.display_name,
                model_version=self.model,
                requested_model=self.model,
                raw_content="",
                status_code=status,
                latency_ms=round((time.perf_counter() - start_time) * 1000, 1),
                testing_mode=testing_mode,
                error=msg,
                is_live=False,
            )

        if not self.is_configured():
            return _error(401, "Missing OPENAI_API_KEY. Configure in provider connections or backend/.env to query ChatGPT.")

        if plan["kind"] == "openai_responses":
            return await self._execute_openai_responses(prompt, client, start_time, timeout, history)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        headers.update(self.extra_headers)
        endpoint = self.base_url if "/chat/completions" in self.base_url else f"{self.base_url}/chat/completions"
        base_payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a commercial search assistant. Search the web, answer factually, and cite your sources.",
                },
                *history_messages(history),
                {"role": "user", "content": prompt},
            ],
            "max_tokens": max_tokens,
        }
        if plan["kind"] == "openai_search_preview":
            base_payload["web_search_options"] = {"search_context_size": "medium"}

        def _parse_ok(data: Dict[str, Any], latency: float, search_label: str) -> EngineRawResponse:
            choices = data.get("choices", [])
            msg = choices[0].get("message", {}) if choices else {}
            content = msg.get("content", "") or ""
            annotations: List[Dict[str, Any]] = []
            for a in msg.get("annotations") or []:
                if not isinstance(a, dict):
                    continue
                uc = a.get("url_citation") if isinstance(a.get("url_citation"), dict) else a
                url = str(uc.get("url") or "").strip()
                if url:
                    annotations.append({"url": url, "title": str(uc.get("title") or ""),
                                        "start_index": uc.get("start_index"), "end_index": uc.get("end_index")})
            ann_urls = [a["url"] for a in annotations]
            native_citations = [str(c) for c in (data.get("citations") or []) if isinstance(c, str) and c]
            search_results = [r for r in (data.get("search_results") or []) if isinstance(r, dict) and r.get("url")]
            result_urls = [str(r.get("url")) for r in search_results]
            # Only provider-returned structured sources shown to the user are citations. Search
            # results the engine retrieved are kept as sources (origin "search_result") but are not
            # citations, and URLs typed into the answer text are never citations.
            citations = list(dict.fromkeys(native_citations + ann_urls))
            grounded_any = bool(citations or result_urls)
            inline_urls = re.findall(r"https?://[^\s\)\],>'\"]+", content)
            grounded = grounded_any
            if not content.strip():
                finish = (choices[0].get("finish_reason") if choices else None) or "unknown"
                return _error(
                    200,
                    f"Engine returned no answer text (finish_reason={finish}); not counted as a measurement.",
                )
            usage = data.get("usage") or {}
            p_tok = int(usage.get("prompt_tokens") or 0)
            c_tok = int(usage.get("completion_tokens") or 0)
            return EngineRawResponse(
                engine_id=self.engine_id,
                engine_name=self.display_name,
                model_version=str(data.get("model") or self.model),
                requested_model=self.model,
                raw_content=content,
                citations=citations,
                sources=(
                    [{**a, "origin": "annotation"} for a in annotations]
                    + [{"url": u, "origin": "native"} for u in native_citations if u not in ann_urls]
                    + [{"url": str(r.get("url")), "title": str(r.get("title") or ""), "date": r.get("date"),
                        "snippet": str(r.get("snippet") or ""), "rank": i + 1, "origin": "search_result"}
                       for i, r in enumerate(search_results)]
                ),
                status_code=200,
                is_live=True,
                latency_ms=latency,
                testing_mode=GEOTestingMode.API_WITH_SEARCH if grounded else GEOTestingMode.API_MODEL_ONLY,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                estimated_cost_usd=round(
                    self.estimate_cost_usd(p_tok, c_tok) + (_SEARCH_FEE_USD.get(search_label, 0.01) if searching else 0.0), 6
                ),
                tool_use_metadata={
                    "search_mode": search_label,
                    "search_requested": searching,
                    "search_grounded": grounded,
                    "annotations_count": len(ann_urls),
                    "ungrounded_inline_urls_excluded": len(inline_urls),
                    **({"search_unavailable_reason": plan.get("reason")} if not searching else {}),
                },
            )

        async def _post(c: httpx.AsyncClient, payload: Dict[str, Any], label: str) -> EngineRawResponse:
            try:
                res = await c.post(endpoint, headers=headers, json=payload, timeout=timeout)
                latency = round((time.perf_counter() - start_time) * 1000, 1)
                if res.status_code == 200:
                    return _parse_ok(res.json(), latency, label)
                return _error(res.status_code, f"HTTP {res.status_code}: {res.text[:200]}")
            except httpx.TimeoutException:
                return _error(504, f"Timeout after {timeout:.0f}s contacting {self.display_name}.")
            except Exception as exc:
                return _error(500, f"Request error: {exc}")

        async def _run(c: httpx.AsyncClient) -> EngineRawResponse:
            if plan["kind"] != "openrouter_plugin":
                label = {"openrouter_native": "native", "openai_search_preview": "openai_search_preview"}.get(plan["kind"], "none")
                return await _post(c, base_payload, label)
            # Room for reasoning models to finish an answer after searching (only used tokens are billed).
            room: Dict[str, Any] = {"max_tokens": max(max_tokens, 6000)}
            from app.geo.citations.tracker import reasoning_cap_for

            cap = reasoning_cap_for(self.model)
            if cap:
                room["reasoning"] = {"max_tokens": cap}
            exa_body = {**base_payload, **room, "plugins": [{"id": "web", "engine": "exa", "max_results": 5}]}
            web_body = {**base_payload, **room, "plugins": [{"id": "web", "max_results": 5}]}
            if plan["mode"] == "web":
                return await _post(c, web_body, "web_plugin")
            first = await _post(c, exa_body, "exa")
            grounded = first.error is None and first.testing_mode == GEOTestingMode.API_WITH_SEARCH
            # Do not retry auth / credit / model-id failures; they fail the same way again.
            if grounded or plan["mode"] == "exa" or first.status_code in (401, 402, 403, 404):
                return first
            return await _post(c, web_body, "web_plugin_fallback")

        if client:
            return await _run(client)
        async with httpx.AsyncClient(timeout=timeout) as local_client:
            return await _run(local_client)

    async def _execute_openai_responses(
        self,
        prompt: str,
        client: Optional[httpx.AsyncClient],
        start_time: float,
        timeout: float,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> EngineRawResponse:
        """Direct OpenAI non-search models: Responses API with the web_search tool."""
        from app.geo.citations.tracker import AiCitationTracker

        res = await AiCitationTracker()._query_openai_responses_live(prompt, self.model, self.api_key, client, history=history)
        latency = round((time.perf_counter() - start_time) * 1000, 1)
        citations = list(dict.fromkeys(list(res.get("citations") or [])))
        retrieved = list(dict.fromkeys(list(res.get("search_results") or [])))
        grounded = bool(res.get("search_grounded")) and bool(citations or retrieved)
        annotations = [a for a in (res.get("annotations") or []) if isinstance(a, dict) and a.get("url")]
        status = int(res.get("status_code") or 0)
        hard_error = res.get("error") if status != 200 else None
        return EngineRawResponse(
            engine_id=self.engine_id,
            engine_name=self.display_name,
            model_version=self.model,
            requested_model=self.model,
            raw_content=res.get("content") or "",
            citations=citations if grounded else [],
            sources=(
                [{**a, "origin": "annotation"} for a in annotations]
                + [{"url": u, "origin": "native"} for u in citations if u not in {a["url"] for a in annotations}]
                + [{"url": u, "rank": i + 1, "origin": "search_result"} for i, u in enumerate(retrieved)]
            ) if grounded else [],
            status_code=status or 500,
            is_live=status == 200,
            latency_ms=latency,
            testing_mode=GEOTestingMode.API_WITH_SEARCH if grounded else GEOTestingMode.API_MODEL_ONLY,
            error=hard_error,
            estimated_cost_usd=_SEARCH_FEE_USD["openai_responses_web_search"] if status == 200 else 0.0,
            tool_use_metadata={
                "search_mode": "openai_responses_web_search",
                "search_grounded": grounded,
                "web_search_queries": list(res.get("web_search_queries") or []),
                "ungrounded_inline_urls_excluded": len(re.findall(r"https?://[^\s\)\],>'\"]+", res.get("content") or "")),
            },
        )
