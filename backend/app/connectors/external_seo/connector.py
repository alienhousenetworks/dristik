"""
Dristik AI External SEO Intelligence Connector (DataForSEO backlinks)

Reads live backlink counts and referring domains from the DataForSEO Backlinks
API for one organization's integration.

Fail-closed rules:
- Credentials are this integration's own BYOK credentials, or the platform
  (.env) credentials only when the integration explicitly chose built-in
  ("env") mode. An empty "auto" integration never silently borrows platform keys.
- "Connected" requires a successful DataForSEO API call, not key presence.
- Every metric comes from a provider response. Missing values are None, never 0,
  and nothing is ever hardcoded.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import httpx

from app.core.config import settings
from app.connectors.base.interface import BaseConnector
from app.connectors.base.telemetry_interface import ExternalTelemetryConnector, ExternalTelemetryResult
from app.connectors.base.models import (
    ConnectorHealth,
    PatchApplicationResult,
    RollbackResult,
)
from app.domain.enums import ConnectorType, ConnectorHealthStatus, MetricProvenanceState
from app.domain.models import RemediationPatch
from app.evidence.models import EvidenceRef

_CONNECTOR_NAME = "DataForSEO Backlink Intelligence"
_NULL_METRICS: Dict[str, Any] = {
    "referring_domains": None,
    "backlink_count": None,
    "organic_keywords_count": None,
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ExternalSeoConnector(BaseConnector, ExternalTelemetryConnector):
    """DataForSEO backlink telemetry for a single tenant integration."""

    def _resolve_credentials(self) -> tuple[Optional[str], Optional[str], str]:
        mode = str(getattr(self.credentials, "credential_mode", "auto") or "auto").lower().strip()
        user_login = (getattr(self.credentials, "username", None) or "").strip() or None
        user_pwd = (
            getattr(self.credentials, "app_password", None)
            or getattr(self.credentials, "api_key", None)
            or ""
        ).strip() or None

        if mode == "env":
            env_login = (getattr(settings, "DATAFORSEO_LOGIN", None) or os.getenv("DATAFORSEO_LOGIN") or "").strip() or None
            env_pwd = (getattr(settings, "DATAFORSEO_PASSWORD", None) or os.getenv("DATAFORSEO_PASSWORD") or "").strip() or None
            return env_login, env_pwd, "env"
        if user_login and user_pwd:
            return user_login, user_pwd, "byok"
        return None, None, "none"

    async def test_connection(self) -> ConnectorHealth:
        login, password, source = self._resolve_credentials()
        if not (login and password):
            return ConnectorHealth(
                provider=ConnectorType.DATAFORSEO,
                status=ConnectorHealthStatus.DISCONNECTED,
                authenticated=False,
                credential_source=source,
                message="DataForSEO credentials are not configured for this integration.",
                last_checked_at=_now(),
            )
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.get(
                    "https://api.dataforseo.com/v3/appendix/user_data",
                    auth=(login, password),
                )
        except httpx.HTTPError as exc:
            return ConnectorHealth(
                provider=ConnectorType.DATAFORSEO,
                status=ConnectorHealthStatus.UNAVAILABLE,
                authenticated=False,
                credential_source=source,
                message=f"DataForSEO could not be reached ({type(exc).__name__}).",
                last_checked_at=_now(),
            )
        if res.status_code in (401, 403):
            return ConnectorHealth(
                provider=ConnectorType.DATAFORSEO,
                status=ConnectorHealthStatus.UNAUTHORIZED,
                authenticated=False,
                credential_source=source,
                message="DataForSEO rejected these API credentials.",
                last_checked_at=_now(),
            )
        task_status = None
        try:
            body = res.json()
            tasks = body.get("tasks") or []
            task_status = (tasks[0] if tasks else {}).get("status_code")
        except ValueError:
            body = {}
        if res.status_code != 200 or task_status not in (None, 20000):
            return ConnectorHealth(
                provider=ConnectorType.DATAFORSEO,
                status=ConnectorHealthStatus.ERROR,
                authenticated=False,
                credential_source=source,
                message=f"DataForSEO verification failed (HTTP {res.status_code}).",
                last_checked_at=_now(),
            )
        return ConnectorHealth(
            provider=ConnectorType.DATAFORSEO,
            status=ConnectorHealthStatus.CONNECTED,
            authenticated=True,
            credential_source=source,
            message="DataForSEO API credentials verified with a live request.",
            last_checked_at=_now(),
        )

    async def discover_site_structure(self) -> Dict[str, Any]:
        return {"endpoints": ["backlinks/summary/live"]}

    async def preview_patch(self, patch: RemediationPatch) -> Dict[str, Any]:
        return {"status": "read_only_telemetry"}

    async def apply_patch(self, patch: RemediationPatch) -> PatchApplicationResult:
        return PatchApplicationResult(
            patch_id=patch.patch_id,
            success=False,
            provider=ConnectorType.DATAFORSEO,
            target_resource="dataforseo:backlinks",
            message="External SEO connector is read-only telemetry",
            applied_at=_now(),
            rollback_supported=False,
        )

    async def rollback_patch(self, patch: RemediationPatch) -> RollbackResult:
        return RollbackResult(
            patch_id=patch.patch_id,
            success=False,
            message="External SEO connector cannot be rolled back",
            rolled_back_at=_now(),
        )

    def _result(self, domain: str, status: str, reason: str) -> ExternalTelemetryResult:
        return ExternalTelemetryResult(
            connector_id="external_seo",
            connector_name=_CONNECTOR_NAME,
            domain=domain,
            status=status,  # type: ignore[arg-type]
            is_connected=False,
            metrics=dict(_NULL_METRICS),
            unavailability_reason=reason,
            provenance_label="UNCONNECTED_FALLBACK",
        )

    async def fetch_telemetry(self, domain: str, **kwargs: Any) -> ExternalTelemetryResult:
        login, password, source = self._resolve_credentials()
        if not (login and password):
            return self._result(
                domain,
                "NOT_CONNECTED",
                "DataForSEO is not connected for this organization. Third-party backlink metrics are unmeasured.",
            )

        from app.connectors.dataforseo.dataforseo_provider import KeywordAndBacklinkProvider

        org_id = getattr(self, "org_id", None)
        if source == "env" and not org_id:
            return self._result(domain, "NOT_CONNECTED",
                                "Built-in DataForSEO requires an organization to bill. Backlink metrics are unmeasured.")
        provider = KeywordAndBacklinkProvider(login=login, password=password, credential_mode=source, org_id=org_id)
        try:
            profile = await asyncio.to_thread(provider.fetch_backlink_profile, domain)
        except Exception as exc:
            from app.connectors.gateway import BudgetExceeded, InsufficientCredits
            if isinstance(exc, BudgetExceeded):
                return self._result(domain, "UNAVAILABLE", str(exc))
            if isinstance(exc, InsufficientCredits):
                return self._result(domain, "UNAVAILABLE", str(exc))
            raise
        if profile.provenance != MetricProvenanceState.MEASURED:
            return self._result(
                domain,
                "UNAVAILABLE",
                "DataForSEO backlink query did not return measured data. Backlink metrics are unmeasured.",
            )

        metrics: Dict[str, Any] = {
            "domain": profile.domain,
            "referring_domains": profile.referring_domains,
            "backlink_count": profile.total_backlinks,
            # The backlinks summary endpoint does not return organic keyword counts.
            "organic_keywords_count": None,
            "credential_source": source,
            "retrieved_at": _now(),
            "endpoint": "/v3/backlinks/summary/live",
        }
        ev_hash = hashlib.sha256(json.dumps(metrics, sort_keys=True, default=str).encode()).hexdigest()
        snippet_parts = []
        if metrics["referring_domains"] is not None:
            snippet_parts.append(f"{metrics['referring_domains']} referring domains")
        if metrics["backlink_count"] is not None:
            snippet_parts.append(f"{metrics['backlink_count']} backlinks")
        ev_ref = EvidenceRef(
            source_type="external",
            source_id=f"dataforseo_backlinks_{profile.domain}",
            evidence_hash=ev_hash,
            url=f"https://{profile.domain}",
            snippet="DataForSEO backlinks summary: " + (", ".join(snippet_parts) or "no counts returned"),
            metadata=metrics,
        )
        return ExternalTelemetryResult(
            connector_id="external_seo",
            connector_name=_CONNECTOR_NAME,
            domain=domain,
            status="CONNECTED",
            is_connected=True,
            metrics=metrics,
            evidence_ref=ev_ref,
            provenance_label="LIVE_EXTERNAL_QUERY",
        )
