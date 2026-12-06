"""Standalone Google AI Overviews Adapter (DataForSEO Organic SERP + load_async_ai_overview).

Distinct from Google AI Mode (Bright Data) and Gemini API: observes the actual
Google Search AI Overview block, its verbatim text, and its reference URLs.
"""
from __future__ import annotations

import base64
import time
from typing import Any, Dict, List, Optional

import httpx

from app.geo.adapters.base import BaseGeoEngineAdapter, EngineRawResponse
from app.geo.models import GEOTestingMode


class GoogleAiOverviewAdapter(BaseGeoEngineAdapter):
    """Observes live Google AI Overviews via DataForSEO SERP API."""

    engine_id = "google_ai_overview"
    display_name = "Google AI Overviews"
    supports_web_search = True
    supports_citations = True
    testing_mode = GEOTestingMode.API_WITH_SEARCH
    default_model = "google_serp_ai_overview"

    def __init__(
        self,
        login: str = "",
        password: str = "",
        location_code: int = 2840,
        language_code: str = "en",
        device: str = "desktop",
    ):
        self.login = (login or "").strip()
        self.password = (password or "").strip()
        self.location_code = location_code
        self.language_code = language_code
        self.device = device
        self.model = self.default_model

    def is_configured(self) -> bool:
        return bool(self.login and self.password)

    async def execute_query(self, prompt: str, **kwargs: Any) -> EngineRawResponse:
        if not self.is_configured():
            return EngineRawResponse(
                engine_id=self.engine_id,
                engine_name=self.display_name,
                model_version=self.model,
                requested_model=self.model,
                query=prompt,
                raw_content="",
                error="DataForSEO credentials not configured for Google AI Overviews.",
                is_live=False,
                testing_mode=self.testing_mode,
            )

        t0 = time.monotonic()
        auth = base64.b64encode(f"{self.login}:{self.password}".encode()).decode()
        payload = [{
            "keyword": prompt[:256],
            "location_code": int(kwargs.get("location_code", self.location_code)),
            "language_code": str(kwargs.get("language_code", self.language_code)),
            "device": str(kwargs.get("device", self.device)),
            "load_async_ai_overview": True,
            "depth": 10,
        }]
        try:
            async with httpx.AsyncClient(timeout=35.0) as http:
                resp = await http.post(
                    "https://api.dataforseo.com/v3/serp/google/organic/live/advanced",
                    headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"},
                    json=payload,
                )
        except Exception as exc:
            return EngineRawResponse(
                engine_id=self.engine_id,
                engine_name=self.display_name,
                model_version=self.model,
                requested_model=self.model,
                query=prompt,
                raw_content="",
                latency_ms=round((time.monotonic() - t0) * 1000, 1),
                error=f"Google AI Overview request failed: {type(exc).__name__}",
                is_live=False,
                testing_mode=self.testing_mode,
            )

        latency = round((time.monotonic() - t0) * 1000, 1)
        if resp.status_code != 200:
            return EngineRawResponse(
                engine_id=self.engine_id,
                engine_name=self.display_name,
                model_version=self.model,
                requested_model=self.model,
                query=prompt,
                raw_content="",
                status_code=resp.status_code,
                latency_ms=latency,
                error=f"DataForSEO returned HTTP {resp.status_code}.",
                is_live=False,
                testing_mode=self.testing_mode,
            )

        body = resp.json()
        tasks = body.get("tasks") or []
        task = tasks[0] if tasks else {}
        results = task.get("result") or []
        items = (results[0].get("items") or []) if results and isinstance(results[0], dict) else []

        aio_item: Optional[Dict[str, Any]] = next(
            (i for i in items if isinstance(i, dict) and i.get("type") == "ai_overview"),
            None,
        )
        if not aio_item:
            return EngineRawResponse(
                engine_id=self.engine_id,
                engine_name=self.display_name,
                model_version=self.model,
                requested_model=self.model,
                query=prompt,
                raw_content="",
                citations=[],
                sources=[],
                status_code=200,
                latency_ms=latency,
                is_live=True,
                testing_mode=self.testing_mode,
                tool_use_metadata={"ai_overview_present": False},
            )

        parts: List[str] = []
        if aio_item.get("markdown"):
            parts.append(str(aio_item["markdown"]))
        for elem in aio_item.get("items") or []:
            if isinstance(elem, dict) and elem.get("text"):
                parts.append(str(elem["text"]))
        raw_text = "\n\n".join(p.strip() for p in parts if p and p.strip())

        citations: List[str] = []
        sources: List[Dict[str, Any]] = []
        for ref in aio_item.get("references") or []:
            if not isinstance(ref, dict):
                continue
            url = str(ref.get("url") or "").strip()
            if url and url not in citations:
                citations.append(url)
                sources.append({
                    "url": url,
                    "domain": ref.get("domain"),
                    "title": ref.get("title"),
                    "source": ref.get("source"),
                })

        return EngineRawResponse(
            engine_id=self.engine_id,
            engine_name=self.display_name,
            model_version=self.model,
            requested_model=self.model,
            query=prompt,
            raw_content=raw_text,
            citations=citations,
            sources=sources,
            status_code=200,
            latency_ms=latency,
            is_live=True,
            testing_mode=self.testing_mode,
            estimated_cost_usd=float(body.get("cost") or 0.0),
            tool_use_metadata={"ai_overview_present": True, "reference_count": len(citations)},
        )
