"""Resolve a catalog AI connection into (adapter provider, model, api key) for one organization.

Catalog connections (integration ids starting with ``int_``) live in the unified
connector store; built-in mode uses Dristik's platform key and is covered by
audit credits. Only VERIFIED/OPERATIONAL connections may be used.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.connectors import catalog as cat
from app.connectors.store import connector_store

# Catalog key -> provider name understood by provider_adapters._invoke
ADAPTER_NAME = {
    "openai": "openai",
    "anthropic": "anthropic",
    "gemini": "gemini",
    "perplexity": "perplexity",
    "groq": "groq",
    "openrouter": "openrouter",
    "together": "together",
    "nvidia": "nvidia",
    "deepseek": "deepseek",
    "xai": "grok",
    "moonshot": "kimi",
}


class LlmConnectionError(RuntimeError):
    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


@dataclass
class ResolvedLlm:
    catalog_key: str
    adapter: str
    model: str
    api_key: str
    mode: str


def is_catalog_connection(provider_id: Optional[str]) -> bool:
    return bool(provider_id) and str(provider_id).startswith("int_")


def resolve(provider_id: str, org_id: str) -> ResolvedLlm:
    from app.connectors.integration_status import compute_status
    from app.domain.enums import IntegrationStatus

    integ = connector_store.get_integration_for_org(provider_id, org_id)
    if integ is None:
        raise LlmConnectionError("Selected model provider is not available in this organization.", 404)
    spec = cat.spec_for_connector_type(integ.provider)
    if spec is None or spec.category != "ai" or spec.key not in ADAPTER_NAME:
        raise LlmConnectionError("Selected connection is not a model provider.", 400)
    status = compute_status(spec, integ)
    if status not in (IntegrationStatus.VERIFIED, IntegrationStatus.OPERATIONAL):
        raise LlmConnectionError("Test the selected model provider successfully before using it for an audit.")
    settings_dict = integ.settings or {}
    mode = str(settings_dict.get("credential_mode") or "byok").lower()
    if mode in ("env", "builtin"):
        values = spec.builtin_values() or {}
        api_key = values.get("api_key", "")
    else:
        creds = connector_store.get_credentials(integ.integration_id)
        api_key = ((creds.extra or {}).get("api_key") if creds else "") or (creds.api_key if creds else "") or ""
    model = str(settings_dict.get("model") or "").strip()
    if not api_key:
        raise LlmConnectionError("Credentials for the selected model provider are missing.")
    if not model:
        raise LlmConnectionError("Set a model ID on the selected model provider before using it for an audit.")
    return ResolvedLlm(spec.key, ADAPTER_NAME[spec.key], model, api_key, "builtin" if mode in ("env", "builtin") else "byok")
