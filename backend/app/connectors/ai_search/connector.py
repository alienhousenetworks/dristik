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

        # Verify with a real provider call. A BYOK key must name its engine
        # (credentials.project_id) so it is never sent to the wrong provider.
        from app.connectors.probes import run_probe
        engine_probe = {
            "Perplexity Sonar": "perplexity", "ChatGPT Search": "openai",
            "Claude": "anthropic", "Google Gemini": "gemini",
        }
        if source == "byok":
            engine = str(getattr(self.credentials, "project_id", "") or "").strip().lower()
            if engine not in ("perplexity", "openai", "anthropic", "gemini"):
                return ConnectorHealth(
                    provider=ConnectorType.LIVE_AI_SEARCH,
                    status=ConnectorHealthStatus.AUTH_REQUIRED,
                    authenticated=False,
                    credential_source="byok",
                    message="Choose which answer engine this API key belongs to (perplexity, openai, anthropic or gemini).",
                    last_checked_at=datetime.now(timezone.utc).isoformat(),
                )
            result = await run_probe(engine, {"api_key": user_token})
            verified = [engine] if result.ok else []
        else:
            verified = []
            result = None
            for name in engines_configured:
                key = env_tokens.get(name)
                if not key:
                    continue
                result = await run_probe(engine_probe[name], {"api_key": key})
                if result.ok:
                    verified.append(name)
        if not verified:
            return ConnectorHealth(
                provider=ConnectorType.LIVE_AI_SEARCH,
                status=ConnectorHealthStatus.UNAUTHORIZED,
                authenticated=False,
                credential_source=source,
                message=(result.message if result else "No answer engine key could be verified."),
                last_checked_at=datetime.now(timezone.utc).isoformat(),
            )
        source_label = "built-in" if source == "env" else "your key"
        return ConnectorHealth(
            provider=ConnectorType.LIVE_AI_SEARCH,
            status=ConnectorHealthStatus.CONNECTED,
            authenticated=True,
            credential_source=source,
            message=f"Live AI Search verified ({source_label}) for: {', '.join(verified)}",
            last_checked_at=datetime.now(timezone.utc).isoformat(),
        )

    async def discover_site_structure(self) -> Dict[str, Any]:
        return {"engines": ["perplexity", "chatgpt_search", "google_ai_overview", "claude_search"]}

    async def preview_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {"status": "read_only_evaluations"}

    async def apply_patch(self, patch: RemediationPatch) -> PatchApplicationResult:
        return PatchApplicationResult(
            patch_id=patch.patch_id,
            success=False,
            provider=ConnectorType.LIVE_AI_SEARCH,
            target_resource="live_ai_search",
            rollback_supported=False,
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
