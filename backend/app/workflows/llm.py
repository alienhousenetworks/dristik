"""Model calls for AI nodes: the platform model or one of the organisation's own provider connections.

Each call returns the text, the tokens used, the model and provider that served it, and the cost: billed by the
provider when it says so, otherwise priced from configured or published rates, otherwise ``None`` (unpriced,
never guessed from another model's price).
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional


class ModelUnavailable(Exception):
    """No model can serve this call (no key, unhealthy connection)."""


def models(org: str) -> List[Dict[str, Any]]:
    """Models a workflow may select: the platform default and the organisation's healthy provider connections."""
    from app.core.config import settings

    out: List[Dict[str, Any]] = []
    creds = settings.get_llm_credentials() if hasattr(settings, "get_llm_credentials") else {}
    out.append({"id": "platform", "label": f"Dristik default ({creds.get('model') or 'platform model'})",
                "available": bool(getattr(settings, "has_active_llm_key", False)), "provider": creds.get("provider")})
    try:
        from app.api.routes.integrations import provider_adapters

        with provider_adapters._db() as conn:  # noqa: SLF001 - read-only listing of this org's connections
            rows = conn.execute("SELECT id, provider, label, model, status FROM uc_provider_credentials WHERE org_id=? ORDER BY created_at",
                                (org,)).fetchall()
        for r in rows:
            out.append({"id": f"conn:{r['id']}", "label": f"{r['label']} ({r['provider']} · {r['model']})",
                        "available": r["status"] == "healthy", "provider": r["provider"], "model": r["model"]})
    except Exception:  # noqa: BLE001 - connections are optional
        pass
    return out


def estimate_cost(model_choice: str, org: str, input_tokens: int, output_tokens: int) -> Optional[float]:
    from app.core.inference.pricing import price_call_from_settings

    m = next((x for x in models(org) if x["id"] == model_choice), None)
    if not m:
        return None
    from app.core.config import settings

    creds = settings.get_llm_credentials() if model_choice == "platform" else {}
    q = price_call_from_settings(provider=m.get("provider") or creds.get("provider"), model=m.get("model") or creds.get("model"),
                                 input_tokens=input_tokens, output_tokens=output_tokens)
    return q.cost_usd


async def complete(org: str, model_choice: str, system: str, user: str, *, max_tokens: int, timeout_s: float,
                   temperature: float = 0.2) -> Dict[str, Any]:
    """One model call. Raises ModelUnavailable, asyncio.TimeoutError or RuntimeError. Recorded in the AI ledger under the
    caller's feature (set with app.data_platform.ai_ledger.ai_context) and this organisation."""
    from app.data_platform.ai_ledger import ai_context

    with ai_context(org):
        return await _complete(org, model_choice, system, user, max_tokens=max_tokens, timeout_s=timeout_s, temperature=temperature)


async def _complete(org: str, model_choice: str, system: str, user: str, *, max_tokens: int, timeout_s: float,
                    temperature: float = 0.2) -> Dict[str, Any]:
    from app.core.config import settings
    from app.core.inference.model_router import ModelRouter, use_provider_override
    from app.core.inference.pricing import price_call_from_settings

    router = ModelRouter()
    if model_choice and model_choice.startswith("conn:"):
        cid = model_choice[5:]
        with use_provider_override(cid, org):
            resp = await asyncio.wait_for(router._generate_chat_completion(  # noqa: SLF001 - the router's provider-aware entry point
                model=None, system_prompt=system, user_prompt=user, temperature=temperature, max_tokens=max_tokens,
                response_format=None), timeout=timeout_s)
    else:
        if not getattr(settings, "has_active_llm_key", False):
            raise ModelUnavailable("No platform model is configured. Pick one of your own model connections.")
        creds = settings.get_llm_credentials()
        resp = await asyncio.wait_for(router._generate_chat_completion(  # noqa: SLF001
            model=creds.get("model"), system_prompt=system, user_prompt=user, temperature=temperature, max_tokens=max_tokens,
            response_format=None), timeout=timeout_s)
    tin, tout = int(resp.get("input_tokens") or 0), int(resp.get("output_tokens") or 0)
    q = price_call_from_settings(provider=resp.get("provider"), model=resp.get("model"), input_tokens=tin, output_tokens=tout,
                                 provider_cost_usd=resp.get("provider_cost_usd"))
    return {"text": resp.get("content") or "", "input_tokens": tin, "output_tokens": tout, "model": resp.get("model"),
            "provider": resp.get("provider"), "cost_usd": q.cost_usd, "cost_basis": q.basis}
