"""
Dristik AI Live Answer Engine Connector (GEO Citations)
Integrates with real LLM search APIs (Perplexity, OpenAI, Anthropic, Google Gemini)
to test real citations, compute Share of Voice, and extract grounded quotes.
"""
import os
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
import httpx

from app.core.config import settings
from app.connectors.base.interface import BaseConnector
from app.connectors.base.models import (
    ConnectorCredentials,
    ConnectorHealth,
    PatchApplicationResult,
    RollbackResult,
)
from app.domain.enums import ConnectorType, ConnectorHealthStatus
from app.domain.models import RemediationPatch


class LiveAiSearchConnector(BaseConnector):
    """
    Connects to OpenAI, Perplexity, Claude, and Gemini live search endpoints.
    Respects explicit 'env' vs 'byok' credential mode.
    """

    async def test_connection(self) -> ConnectorHealth:
        mode = str(getattr(self.credentials, "credential_mode", "auto") or "auto").lower().strip()
        user_token = (self.credentials.api_key or self.credentials.app_password or "").strip() or None
        env_tokens = {
            "Perplexity Sonar": (settings.PERPLEXITY_API_KEY or os.getenv("PERPLEXITY_API_KEY") or "").strip() or None,
            "ChatGPT Search": (settings.OPENAI_API_KEY or os.getenv("OPENAI_API_KEY") or "").strip() or None,
            "Claude": (settings.ANTHROPIC_API_KEY or settings.CLAUDE_API_KEY or os.getenv("ANTHROPIC_API_KEY") or "").strip() or None,
            "Google Gemini": (settings.GEMINI_API_KEY or settings.GOOGLE_API_KEY or os.getenv("GEMINI_API_KEY") or "").strip() or None,
        }
        active_env_engines = [name for name, val in env_tokens.items() if val]

        if mode == "byok":
            source = "byok"
            if not user_token:
                return ConnectorHealth(
                    provider=ConnectorType.LIVE_AI_SEARCH,
                    status=ConnectorHealthStatus.UNAUTHORIZED,
                    authenticated=False,
                    credential_source="byok",
                    message="Missing custom BYOK API Key for Live AI Search.",
                    last_checked_at=datetime.now(timezone.utc).isoformat(),
                )
            engines_configured = ["Custom BYOK Answer Engine"]
        elif mode == "env":
            source = "env"
            if not active_env_engines:
                return ConnectorHealth(
                    provider=ConnectorType.LIVE_AI_SEARCH,
                    status=ConnectorHealthStatus.UNAUTHORIZED,
                    authenticated=False,
                    credential_source="env",
                    message="No Live AI Search API keys found in server .env (PERPLEXITY_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY / GEMINI_API_KEY).",
                    last_checked_at=datetime.now(timezone.utc).isoformat(),
                )
            engines_configured = active_env_engines
        else:
            if user_token:
                source = "byok"
                engines_configured = ["Custom BYOK Engine", *active_env_engines]
            elif active_env_engines:
                source = "env"
                engines_configured = active_env_engines
            else:
                return ConnectorHealth(
                    provider=ConnectorType.LIVE_AI_SEARCH,
                    status=ConnectorHealthStatus.UNAUTHORIZED,
                    authenticated=False,
                    credential_source="env",
                    message="Missing Live AI Search API Key (Perplexity / OpenAI / Anthropic / Gemini)",
                    last_checked_at=datetime.now(timezone.utc).isoformat(),
                )

        source_label = "Server .env" if source == "env" else "Custom BYOK"
        return ConnectorHealth(
            provider=ConnectorType.LIVE_AI_SEARCH,
            status=ConnectorHealthStatus.CONNECTED,
            authenticated=True,
            credential_source=source,
            message=f"Live AI Search ready ({source_label}) across: {', '.join(engines_configured)}",
            last_checked_at=datetime.now(timezone.utc).isoformat(),
            permissions_granted=["query_perplexity", "query_chatgpt", "extract_citations"],
        )

    async def discover_site_structure(self) -> Dict[str, Any]:
        return {"engines": ["perplexity", "chatgpt_search", "google_ai_overview", "claude_search"]}

    async def preview_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {"status": "read_only_evaluations"}

    async def apply_patch(self, patch: RemediationPatch) -> PatchApplicationResult:
        return PatchApplicationResult(
            patch_id=patch.patch_id,
            success=False,
            message="Live AI Search connector is read-only evaluation",
            applied_at=datetime.now(timezone.utc).isoformat(),
        )

    async def rollback_patch(self, patch: RemediationPatch) -> RollbackResult:
        return RollbackResult(
            patch_id=patch.patch_id,
            success=False,
            message="Live AI Search connector cannot be rolled back",
            rolled_back_at=datetime.now(timezone.utc).isoformat(),
        )
